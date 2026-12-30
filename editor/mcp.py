"""The MCP side: any MCP client (an LLM tool or assistant) as one more client of the API, over JSON-RPC.

Like the browser UI, it only calls api.py: same path checks, same refusals. It reads (worktrees, folders, git
status, files, diffs), reads what the UI publishes (open tabs, selection, unsaved text, notes), and opens or closes
tabs in the UI. It has no tool that writes a file or git: saving, creating, staging and committing stay with the
user. Transport (POST /mcp, bearer token) is the server's job; this module turns one JSON-RPC message into its answer.
"""

import difflib
import json

from editor import __version__, agent, api
from editor import settings as settings_module
from editor.files import NotText
from editor.git import GitError
from editor.paths import PathRefused, worktree_name_of
from editor.session import MAX_REPLY, NOTE_TYPES

SERVER_INFO = {'name': 'lgp7-ide', 'version': __version__}
PROTOCOL_VERSIONS = ('2025-06-18', '2025-03-26', '2024-11-05')
INSTRUCTIONS = (
    "The user's local code editor. editor_view says which worktree, tabs, file and selection the user has in front "
    'of them, and which tabs have unsaved changes (unsaved_changes shows them). '
    'Notes are an extension of your context with the user. A plain note is a queue, not a log: list_notes (the queue '
    'only, unless you pass `types`), handle each one, then clear_notes for the handled ids in the same turn (a read '
    'note is never left behind; clear_notes refuses runbook and context ids). Leave notes back with add_note, in one of three forms: '
    '(1) a plain note — just `text`, on a file\'s lines, a whole file, or the worktree itself (the queue); '
    '(2) a runbook — a Markdown entity: `markdown` starting with a frontmatter block `---\ntype: ops.runbook\n---` '
    '(title in frontmatter `title:` or the first `#` heading). Every fenced code block in the body is one step\'s '
    'command; the paragraph (or heading) right before the block is what the command does — the step\'s brief. '
    'Equivalently, `title` + `steps` (each {"text": <the brief>, "command": <the shell command>}) is serialized to '
    'the same Markdown. A runbook opens in the editor as that Markdown — the commands as code blocks with a copy '
    'button, a done checkbox and a result field per step — beside a terminal of its own for the note. Every note has '
    'an id, shown in the editor\'s UI next to it. list_notes returns summaries (id, type, where, title/preview, '
    'state, updated; a runbook\'s steps as n/done only) — get_note(id) returns one note in full (the Markdown text and '
    'the parsed steps n, text, command, done, result); `full: true` on list_notes returns all in full. Set a '
    'step\'s done and/or pasted result with note_step (`step` is its 1-based n in get_note); swap a corrected '
    'runbook whole with `replace: <note id>` in add_note (by id — also works when its worktree is gone). '
    '(3) a context — `type: "context"` with `text`: the state of this worktree (what is in progress, decisions taken), '
    'not a to-do. It is not in the queue: list_notes skips it unless you pass `types: ["context"]` (do that at '
    'session start), and the note cap never prunes it — it goes away only with the worktree. A context has a state '
    '(open/done, `state`) and an `updated` timestamp: close it with set_note_state (state "done"), and rewrite it in '
    'place with `replace: <note id>` in add_note instead of stacking new ones. Remove any note — runbook or context '
    'included — with delete_note(id); clear_notes is only the queue sweep. note_history(id) shows a note\'s previous '
    'versions. Hard limits: 50 '
    'queue notes on one file, 100 without a file per worktree (runbooks and contexts do not count toward them), 50 command blocks per runbook. '
    'Answer a note with reply_note (read-only for the user; max 500 characters — 200, plain text, on a note on code lines, whose reply shows inside the code widget). '
    'plugin_problems lists what the editor\'s '
    'plugins found (syntax errors, lint), also in unsaved text; plugin_status says which plugins work; '
    'worktree_info gives a worktree\'s place (main or linked worktree, and where the main is), branch, upstream, recent commits, pull request and the commit identity. You can open or close '
    'tabs in the editor; saving, creating files, staging and committing are the user\'s, not available here. When files changed behind the editor\'s back (a plugin wrote them, git ran elsewhere), call refresh so its tree and git status are re-read. '
    'get_settings / set_setting read and write the editor\'s local settings (settings.user.toml) — e.g. set default_worktree, or a worktree\'s harness_cwd when the user asks for a per-machine setup, or harness_cwd_global = true on the default worktree so every harness run starts in its harness_cwd; they apply without a restart.'
)
# What a tool may raise that is the caller's problem, answered as a tool error rather than a protocol error.
TOOL_ERRORS = (PathRefused, FileNotFoundError, IsADirectoryError, NotText, GitError, KeyError, ValueError)


class ToolError(Exception):
    """A tool refused the call; the message goes back to the client."""


def _schema(properties: dict | None = None, required: tuple = ()) -> dict:
    return {'type': 'object', 'properties': properties or {}, 'required': list(required), 'additionalProperties': False}


WORKTREE = {'type': 'string', 'description': 'A worktree name as list_worktrees gives it.'}
PATH = {'type': 'string', 'description': 'A path relative to the worktree.'}
KIND = {'type': 'string', 'enum': ['file', 'diff'], 'description': "'file' (the default) or 'diff' (against HEAD)."}

TOOLS = {
    'editor_view': (
        'What the user has open: worktree, tabs, active tab, selection (path, lines, text), unsaved tabs.',
        _schema(),
    ),
    'unsaved_changes': (
        'The changes the user typed but did not save, as a unified diff against the file on disk.',
        _schema({'path': {'type': 'string', 'description': 'One unsaved file; all of them when left out.'}}),
    ),
    'list_notes': (
        'Notes the user left for you, oldest first; each has an id (the same id the editor UI shows), a type, and '
        'an updated timestamp. By default only the queue — plain notes (type "note"): handle each, then '
        'clear_notes in the same turn. Pass `types` to also list "runbook" and/or "context" (the worktree\'s state — '
        'list those at session start with types ["context"]; each has state open/done). Summaries by default: placement, '
        'title/preview, state — and a runbook\'s steps as [{n, done}] — no full text (runbooks can be kilobytes). '
        'get_note(id) returns one note in full; `full: true` returns every matching note in full (text, steps with '
        'command/result).',
        _schema({'types': {'type': 'array', 'items': {'type': 'string', 'enum': ['note', 'runbook', 'context']},
                           'description': 'Which types to list; the queue only (["note"]) when left out.'},
                 'full': {'type': 'boolean', 'description': 'Full notes (text, step results) instead of summaries.'}}),
    ),
    'get_note': (
        'One note in full by its id (as list_notes gives it and the editor UI shows): its text, and a runbook\'s '
        'steps numbered [{n, text, command, done, result}] — fetch notes one at a time, not all in the list.',
        _schema({'id': {'type': 'integer', 'description': 'The note\'s id.'}}, ('id',)),
    ),
    'delete_note': (
        'Delete one note by id, whatever its type — a runbook clears whole (its terminal with it); a context can '
        'also just be closed with set_note_state. Works even when the note\'s worktree is gone from the root: notes '
        'are reachable by id alone. (clear_notes, the queue sweep, refuses non-queue ids on purpose.)',
        _schema({'id': {'type': 'integer', 'description': 'The note\'s id.'}}, ('id',)),
    ),
    'note_history': (
        'A note\'s previous states, newest first — the few versions kept before each edit/replace, so a lost edit '
        'can be recovered.',
        _schema({'id': {'type': 'integer', 'description': 'The note\'s id.'}}, ('id',)),
    ),
    'clear_notes': (
        'Clear queue notes once handled: call with the handled ids (or all) in the same turn as you read them — a whole checklist clears with its one id. Never clear a note you have not handled. Runbooks and contexts are not queue: clearing their ids is refused — close a context with set_note_state instead.',
        _schema({'ids': {'type': 'array', 'items': {'type': 'integer'}, 'description': 'Which queue notes; all of them when left out.'}}),
    ),
    'add_note': (
        "Leave a note for the user, as they would from the editor: on a file's lines, a whole file, or the worktree "
        'itself. Hard limits: at most 50 notes on one file, 100 without a file per worktree, 50 command blocks per '
        'runbook. A runbook (not on lines) is a Markdown entity — either `markdown` starting with a frontmatter block '
        '`---\\ntype: ops.runbook\\n---` (title in frontmatter `title:` or the first `#` heading; every fenced code '
        'block is a step\'s command, the paragraph or heading right before it what the command does), or `title` + '
        '`steps`, each step {"text": brief, "command": shell command?} — serialized to the same Markdown. The editor '
        'opens it as that Markdown page — the commands as code blocks with a copy button, a done checkbox and a '
        'result field per step — beside a terminal of its own for the note. `replace` is a note id (a runbook being '
        'corrected): it is deleted and the new one added in the same call, so no stale steps are left behind. '
        'A `type: "context"` note is the worktree\'s state, not a to-do: plain text only (no markdown/steps/lines), out of '
        'the queue, with a state (`state`: open/done) and an updated timestamp — list contexts with list_notes '
        'types ["context"], close one with set_note_state, rewrite it via `replace`.',
        _schema(
            {
                'worktree': {**WORKTREE, 'description': "A worktree name as list_worktrees gives it; can be left out when `replace` is given (the replaced note's worktree is used)."},
                'path': {**PATH, 'description': "A file; '' or left out for the worktree itself."},
                'on': {'type': 'string', 'enum': ['file', 'diff', 'info'], 'description': "Where the note is shown; 'file' when left out."},
                'from_line': {'type': 'integer', 'minimum': 1},
                'to_line': {'type': 'integer', 'minimum': 1},
                'quote': {'type': 'string', 'description': 'The quoted lines, when the note is on lines.'},
                'text': {'type': 'string', 'description': 'The note (a runbook given as markdown carries its own text there).'},
                'title': {'type': 'string', 'description': 'A runbook\'s title, when steps are given.'},
                'type': {'type': 'string', 'enum': ['note', 'runbook', 'context'], 'description': 'note (the queue, the default), runbook (markdown/steps — refused without them), or context (plain text: the worktree\'s state, not a to-do; not in the queue, closed with set_note_state, rewritten via replace). Left out: runbook when markdown or steps are given, else note.'},
                'state': {'type': 'string', 'enum': ['open', 'done'], 'description': 'A context\'s state; "open" when left out.'},
                'markdown': {'type': 'string', 'description': 'The runbook as a Markdown entity: frontmatter `---\\ntype: ops.runbook\\ntitle: …\\n---`, then the steps — a paragraph (what the command does) before each fenced code block (the command).'},
                'steps': {'type': 'array', 'maxItems': 50, 'items': {'type': 'object', 'properties': {
                    'text': {'type': 'string', 'description': 'The step\'s brief — what to do.'},
                    'command': {'type': 'string', 'description': 'The shell command to run — a code block with a copy button.'},
                }, 'required': ['text'], 'additionalProperties': False}},
                'replace': {'type': 'integer', 'description': 'A note id to replace with this one in the same call (the note\'s own worktree is used — worktree can be left out then, also when that worktree is gone from the root).'},
            },
        ),
    ),
    'note_step': (
        'Set one step of a runbook note: tick it done and/or attach the output the user pasted. `step` is the '
        "1-based position among the runbook Markdown's code blocks, as list_notes numbers them (n).",
        _schema({'id': {'type': 'integer', 'description': 'The runbook note, as list_notes gives it.'},
                 'step': {'type': 'integer', 'minimum': 1},
                 'done': {'type': 'boolean'},
                 'result': {'type': 'string', 'description': 'The step\'s output, pasted by the user.'}},
                ('id', 'step')),
    ),
    'set_note_state': (
        'Close or reopen a context note: its state to done (or back to open). Only a context has a state — the '
        'worktree\'s state, not a to-do; plain notes and runbooks have none (those are cleared or left alone). Context '
        'notes also carry an `updated` timestamp; list them with list_notes types ["context"].',
        _schema({'id': {'type': 'integer', 'description': 'The context note, as list_notes gives it.'},
                 'state': {'type': 'string', 'enum': ['open', 'done']}}, ('id', 'state')),
    ),
    'reply_note': (
        "Set your own short reply on a note; call again to replace it. Shown to the user read-only: they cannot edit it. "
        "Max 500 characters — 200, plain text, on a note on code lines, whose reply shows inside the code widget.",
        _schema({'id': {'type': 'integer', 'description': 'The note, as list_notes gives it.'},
                 'reply': {'type': 'string', 'maxLength': MAX_REPLY}}, ('id', 'reply')),
    ),
    'plugin_problems': (
        "Problems the editor's plugins found (line, column, message, severity, plugin), from the last save, or from "
        'the unsaved text once the user paused typing. Kept in memory: gone after an editor restart.',
        _schema(
            {'worktree': WORKTREE, 'path': {**PATH, 'description': 'One file (needs worktree); every file with problems when left out.'}}
        ),
    ),
    'plugin_status': ('Each enabled plugin: ok, unavailable (never runs) or failing (its last call failed), and why.', _schema()),
    'get_settings': (
        'The editor\'s local settings that matter for sessions, read live: default_worktree (the worktree the '
        'editor opens on when the browser has none pinned), agent_cli (the harness binary the Agent CLI page runs), '
        'agent_name (the nickname the Agent CLI chat shows for the agent\'s messages), agent_cli_paths (extra harness '
        'paths for its dropdown), and the per-worktree [worktrees."<name>"] tables — harness_cwd, the folder the '
        'Agent CLI starts in for that worktree, and harness_cwd_global (on the default worktree: true makes its '
        'harness_cwd the start dir of every worktree\'s harness runs — one place to start from, e.g. at work).',
        _schema(),
    ),
    'set_setting': (
        'Set one of those settings: written to settings.user.toml (the local, git-ignored file, comments kept) and '
        'applied at once, no restart. key "default_worktree" (a worktree name or an absolute path under the root — '
        'refused when nothing matches), "agent_cli" (a binary name or path; "auto" = first of vibe/claude on PATH), '
        '"agent_name" (the agent\'s nickname in the Agent CLI chat, up to 50 characters), "agent_cli_paths" (a list of '
        'extra full paths), "harness_cwd" (requires worktree: the folder the Agent CLI starts in for that '
        'worktree, e.g. a parent directory when the editor is started from one), or "harness_cwd_global" (requires '
        'worktree, a boolean: set it true on the default worktree and its harness_cwd becomes the start dir of every '
        'worktree\'s harness runs).',
        _schema(
            {
                'key': {'type': 'string', 'enum': ['default_worktree', 'agent_cli', 'agent_name', 'agent_cli_paths', 'harness_cwd', 'harness_cwd_global']},
                'value': {'description': 'A string — a list of path strings for agent_cli_paths, a boolean for harness_cwd_global.'},
                'worktree': {**WORKTREE, 'description': 'Required for keys "harness_cwd" and "harness_cwd_global".'},
            },
            ('key', 'value'),
        ),
    ),
    'worktree_info': (
        "A worktree's metadata: kind ('main', 'linked' or 'folder') and, for a linked worktree (`git worktree add`), "
        'main_worktree (its name, or its path when outside the root), branch, upstream (remote branch, ahead/behind as '
        'last fetched), last 3 commits, the pull request a plugin found for the branch (number, title, state, url, '
        'draft, base, head, review, checks), and the author/committer name and email git would use for a commit there (user).',
        _schema({'worktree': {**WORKTREE, 'description': 'A worktree name; the one on screen when left out.'}}),
    ),
    'list_worktrees': (
        'Every worktree (git checkout, or plain folder) the editor knows.',
        _schema({'refresh': {'type': 'boolean', 'description': 'Search the root for checkouts again.'}}),
    ),
    'list_folder': (
        'The entries of one folder of a worktree.',
        _schema({'worktree': WORKTREE, 'path': {**PATH, 'description': "A folder; '' for the top."}}, ('worktree',)),
    ),
    'git_status': ("A worktree's branch and changed files (git status codes).", _schema({'worktree': WORKTREE}, ('worktree',))),
    'read_file': (
        'A text file as saved on disk, with line numbers.',
        _schema(
            {
                'worktree': WORKTREE,
                'path': PATH,
                'from_line': {'type': 'integer', 'minimum': 1},
                'to_line': {'type': 'integer', 'minimum': 1},
            },
            ('worktree', 'path'),
        ),
    ),
    'file_diff': ('A file against HEAD, as a unified diff.', _schema({'worktree': WORKTREE, 'path': PATH}, ('worktree', 'path'))),
    'open_tab': (
        "Open a file or its diff as a tab in the user's editor, in the worktree the user is on.",
        _schema({'path': PATH, 'kind': KIND}, ('path',)),
    ),
    'close_tab': (
        "Close a tab in the user's editor (the user is asked first if it has unsaved changes).",
        _schema({'path': PATH, 'kind': KIND}, ('path',)),
    ),
    'refresh': (
        "Tell the user's editor that files under a worktree changed behind its back (a plugin wrote them, git ran "
        'elsewhere): the tree, the git status and the open tabs are re-read. The worktree on screen when left out.',
        _schema({'worktree': {**WORKTREE, 'description': 'A worktree name; the one on screen when left out.'}}),
    ),
    'approve': (
        'Answer one permission prompt of a headless agent run: allow or deny the tool call. The harness calls this '
        'itself (claude --permission-prompt-tool) when the agent_permission setting is "ask"; the editor page shows '
        'the user a yes/no modal and answers here. Denied when the page does not answer in time.',
        _schema({'tool_name': {'type': 'string', 'description': 'The tool the agent wants to run.'},
                 'input': {'type': 'object', 'description': 'The tool call\'s arguments.'}}, ('tool_name',)),
    ),
}


# Tools


def _view(ctx: api.Context) -> dict:
    view = ctx.session.view()
    if view is None:
        raise ToolError('no editor window has published its view yet: is the editor open in a browser?')
    return view


def _editor_view(ctx: api.Context, args: dict) -> dict:
    view = _view(ctx)
    unsaved = view.pop('unsaved')
    return {**view, 'unsaved': sorted(unsaved)}


def _unsaved_changes(ctx: api.Context, args: dict) -> str:
    view = _view(ctx)
    unsaved = view['unsaved']
    wanted = [args['path']] if 'path' in args else sorted(unsaved)
    parts = []
    for path in wanted:
        if path not in unsaved:
            raise ToolError(f'{path} has no unsaved changes')
        saved = api.get_file(ctx, {'w': view['worktree'], 'path': path})
        before = saved['text'] if saved['kind'] == 'text' else ''
        lines = difflib.unified_diff(
            before.splitlines(keepends=True), unsaved[path].splitlines(keepends=True), f'{path} (saved)', f'{path} (unsaved)'
        )
        parts.append(''.join(lines) or f'{path}: no difference')
    return '\n'.join(parts) if parts else 'No unsaved changes.'


def _list_notes(ctx: api.Context, args: dict) -> list[dict]:
    """The notes of the asked-for types — the queue (plain notes) when no types are given. Summaries by default:
    id, type, placement, title/preview, state, updated, and a runbook's steps as [{n, done}] — no full text and no
    step results (runbooks can be kilobytes). `full: true` returns every matching note in full, with the steps
    numbered (n) and their text/command/result, as before; get_note(id) returns one note in full."""
    types = args.get('types') or ['note']
    if any(t not in NOTE_TYPES for t in types):
        raise ToolError(f'types are any of {NOTE_TYPES}')
    if args.get('full'):
        notes = []
        for note in ctx.session.notes():
            if (note.get('type') or 'note') not in types:
                continue
            note = dict(note)
            if note.get('steps'):
                note['steps'] = [{'n': index + 1, **step} for index, step in enumerate(note['steps'])]
            notes.append(note)
        return notes
    return ctx.session.summaries(tuple(types))


def _get_note(ctx: api.Context, args: dict) -> dict:
    """One note in full — its text, and a runbook's steps numbered (n) with text/command/done/result. The note's id
    is shown in the editor's UI next to it."""
    note = ctx.session.full_note(int(args['id']))
    if note.get('steps'):
        note['steps'] = [{'n': index + 1, **step} for index, step in enumerate(note['steps'])]
    return note


def _delete_note(ctx: api.Context, args: dict) -> dict:
    """Delete one note by id, whatever its type (a runbook clears whole, its terminal with it) — the same delete
    the editor's UI offers. The worktree does not need to exist anymore: notes are reachable by id alone."""
    note_id = int(args['id'])
    ctx.session.delete_note(note_id)
    return {'deleted': note_id}


def _note_history(ctx: api.Context, args: dict) -> list[dict]:
    """A note's previous states (newest first) — the few versions kept before each edit/replace, so a lost edit can
    be recovered."""
    return ctx.session.note_history(int(args['id']))


def _clear_notes(ctx: api.Context, args: dict) -> dict:
    return {'cleared': ctx.session.clear_notes(args.get('ids'))}


def _add_note(ctx: api.Context, args: dict) -> dict:
    """The model leaves a note for the user, through the same checks as the page's own notes — a plain note, a
    runbook as a Markdown entity (`markdown`, frontmatter type: ops.runbook), or structured `steps` + title
    (serialized to the same Markdown); replace swaps another note out in the same call."""
    replace = args.get('replace')
    if replace is not None:
        old = ctx.session.find_summary(int(replace))
        if old is None:
            raise ToolError(f'no note {replace} to replace')
        name = old['worktree']  # replaced by id: works even when that worktree is gone from the root
    else:
        name = args.get('worktree')
        if not name:
            raise ToolError('add_note needs a worktree (or replace: a note id)')
        api.worktree_dir(ctx.worktrees, name)  # refuses an unknown worktree
    text = str(args.get('text') or '').strip()
    steps = args.get('steps')
    markdown = args.get('markdown')
    if not text and not steps and markdown is None:
        raise ValueError('a note needs text (or markdown / steps with a title)')
    note = {
        'worktree': name,
        'path': args.get('path') or '',
        'from_line': args.get('from_line'),
        'to_line': args.get('to_line'),
        'quote': args.get('quote'),
        'text': text,
    }
    if steps is not None:
        note['steps'] = steps
        note['title'] = str(args.get('title') or '')
    if markdown is not None:
        note['markdown'] = str(markdown)
    if args.get('type'):
        note['type'] = args['type']
    if args.get('state'):  # a context's state (open/done)
        note['state'] = args['state']
    on = args.get('on') if args.get('on') in ('diff', 'info') else 'file'
    note['on'] = 'worktree' if not note['path'] else on
    return {'id': ctx.session.add_note(note, replace=int(replace) if replace is not None else None)}


def _note_step(ctx: api.Context, args: dict) -> dict:
    step = ctx.session.set_step(int(args['id']), int(args['step']), done=args.get('done'), result=args.get('result'))
    return {'id': int(args['id']), 'step': int(args['step']), **step}


def _set_note_state(ctx: api.Context, args: dict) -> dict:
    return ctx.session.set_note_state(int(args['id']), args['state'])


def _reply_note(ctx: api.Context, args: dict) -> dict:
    reply = str(args['reply'])
    # The length cap depends on the note (shorter on code lines); Session.reply_note raises ValueError when over.
    ctx.session.reply_note(int(args['id']), reply)
    return {'id': int(args['id']), 'reply': reply}


def _plugin_problems(ctx: api.Context, args: dict) -> list[dict]:
    if 'path' in args:
        params = {'w': args['worktree'], 'path': args['path']}
        return [{'worktree': args['worktree'], 'path': args['path'], **api.get_problems(ctx, params)}]
    found = ctx.plugins.all_problems() if ctx.plugins else []
    return [entry for entry in found if args.get('worktree') in (None, entry['worktree'])]


def _list_worktrees(ctx: api.Context, args: dict) -> dict:
    return api.get_worktrees(ctx, {'refresh': '1'} if args.get('refresh') else {})


def _list_folder(ctx: api.Context, args: dict) -> dict:
    return api.get_tree(ctx, {'w': args['worktree'], 'path': args.get('path', '')})


def _git_status(ctx: api.Context, args: dict) -> dict:
    return api.get_status(ctx, {'w': args['worktree']})


def _read_file(ctx: api.Context, args: dict) -> str:
    file = api.get_file(ctx, {'w': args['worktree'], 'path': args['path']})
    if file['kind'] != 'text':
        raise ToolError(f"{args['path']} is not text ({file.get('reason') or file.get('type')})")
    lines = file['text'].splitlines()
    first = args.get('from_line', 1)
    last = args.get('to_line', len(lines))
    width = len(str(last))
    return '\n'.join(f'{number:>{width}}| {lines[number - 1]}' for number in range(first, min(last, len(lines)) + 1))


def _file_diff(ctx: api.Context, args: dict) -> str:
    rows = api.get_diff(ctx, {'w': args['worktree'], 'path': args['path']})['rows']
    out = []
    for row in rows:
        if row['kind'] == 'fold':
            out.append(f"@@ {row['count']} unchanged lines @@")
        elif row['kind'] == 'same':
            out.append(f" {row['left']}")
        else:
            if row.get('left') is not None:
                out.append(f"-{row['left']}")
            if row.get('right') is not None:
                out.append(f"+{row['right']}")
    return '\n'.join(out) if any(row['kind'] not in ('fold', 'same') for row in rows) else 'No difference with HEAD.'


def _tab_command(ctx: api.Context, args: dict, action: str) -> dict:
    view = _view(ctx)
    kind = args.get('kind', 'file')
    if kind not in ('file', 'diff'):
        raise ToolError("kind is 'file' or 'diff'")
    api._target(ctx, {'w': view['worktree'], 'path': args['path']})  # the same path checks as every API call
    seq = ctx.session.send_command({'action': action, 'kind': kind, 'path': args['path'], 'worktree': view['worktree']})
    return {'sent': seq, 'worktree': view['worktree']}


def _approve(ctx: api.Context, args: dict) -> dict:
    """Park the prompt until the editor page answers (its yes/no modal, via PUT /api/agent/approve); deny on
    timeout. The answer goes back in the shape claude's --permission-prompt-tool expects."""
    tool = str(args.get('tool_name') or '')
    inp = args.get('input') if isinstance(args.get('input'), dict) else {}
    allow = agent.request_approval(ctx, tool, inp)
    return {'behavior': 'allow' if allow else 'deny', **({'updatedInput': inp} if allow else {})}


def _refresh(ctx: api.Context, args: dict) -> dict:
    worktree = args.get('worktree') or _view(ctx)['worktree']
    api.get_worktree(ctx, {'w': worktree})  # the same worktree check as every API call
    seq = ctx.session.send_command({'action': 'refresh', 'worktree': worktree})
    return {'sent': seq, 'worktree': worktree}


def _get_settings(ctx: api.Context, args: dict) -> dict:
    return {
        'default_worktree': settings_module.read_scalar('default_worktree', '') or '',
        'agent_cli': agent.agent_cli_value(ctx.settings),
        'agent_name': settings_module.read_scalar('agent_name', 'agent') or 'agent',
        'agent_cli_paths': list(settings_module.read_scalar('agent_cli_paths', []) or []),
        'worktrees': {name: settings_module.read_worktree_table(name)
                     for name in ctx.worktrees.names if settings_module.read_worktree_table(name)},
    }


def _set_setting(ctx: api.Context, args: dict) -> dict:
    """set_setting: one whitelisted local setting, written to settings.user.toml (comments kept) and applied at
    once — default_worktree and harness_cwd are read live per request, agent_cli has an in-memory override."""
    key = args.get('key')
    value = args.get('value')
    worktree = args.get('worktree')
    if key == 'harness_cwd':
        if not worktree:
            raise ToolError('harness_cwd needs the worktree it is for')
        api.worktree_dir(ctx.worktrees, worktree)  # a known worktree only
        if not isinstance(value, str) or not value.strip():
            raise ToolError('harness_cwd is a folder path')
        settings_module.write_worktree_key(worktree, 'harness_cwd', value.strip())
    elif key == 'harness_cwd_global':
        if not worktree:
            raise ToolError('harness_cwd_global needs the worktree it is for — set it on the default worktree')
        api.worktree_dir(ctx.worktrees, worktree)  # a known worktree only
        if not isinstance(value, bool):
            raise ToolError('harness_cwd_global is a boolean (true: this worktree\'s harness_cwd starts every harness run)')
        settings_module.write_worktree_key(worktree, 'harness_cwd_global', value)
    elif key in ('default_worktree', 'agent_cli', 'agent_name'):
        if not isinstance(value, str):
            raise ToolError(f'{key} is a string')
        value = value.strip()
        if key == 'agent_name':
            if not value or len(value) > 50 or any(char in value for char in '\x00\n\r'):
                raise ToolError('agent_name is a short label for the chat, up to 50 characters')
            settings_module.write_scalar('agent_name', value)
            return _get_settings(ctx, args)
        if key == 'default_worktree':
            if value:
                resolved = worktree_name_of(ctx.worktrees, value)
                if resolved is None:
                    raise ToolError(f'no worktree matches {value!r} — a name as list_worktrees gives it, or an absolute path under the root')
                value = resolved
        else:
            if not value or len(value) > 200 or any(char in value for char in '\x00\n\r'):
                raise ToolError('agent_cli is a binary name or a path, up to 200 characters')
            agent.set_agent_cli(value)
        settings_module.write_scalar(key, value)
    elif key == 'agent_cli_paths':
        if not isinstance(value, list) or not all(isinstance(item, str) and item.strip() for item in value):
            raise ToolError('agent_cli_paths is a list of path strings')
        settings_module.write_scalar('agent_cli_paths', [item.strip() for item in value])
    else:
        raise ToolError('key is one of: default_worktree, agent_cli, agent_cli_paths, harness_cwd, harness_cwd_global (the last two with worktree)')
    return _get_settings(ctx, args)


HANDLERS = {
    'editor_view': _editor_view,
    'unsaved_changes': _unsaved_changes,
    'list_notes': _list_notes,
    'get_note': _get_note,
    'delete_note': _delete_note,
    'note_history': _note_history,
    'clear_notes': _clear_notes,
    'add_note': _add_note,
    'note_step': _note_step,
    'set_note_state': _set_note_state,
    'reply_note': _reply_note,
    'plugin_problems': _plugin_problems,
    'plugin_status': lambda ctx, args: {'plugins': ctx.plugins.statuses() if ctx.plugins else [], 'log': ctx.plugins.log() if ctx.plugins else []},
    'get_settings': _get_settings,
    'set_setting': _set_setting,
    'worktree_info': lambda ctx, args: api.get_worktree(ctx, {'w': args.get('worktree') or _view(ctx)['worktree']}),
    'list_worktrees': _list_worktrees,
    'list_folder': _list_folder,
    'git_status': _git_status,
    'read_file': _read_file,
    'file_diff': _file_diff,
    'open_tab': lambda ctx, args: _tab_command(ctx, args, 'open'),
    'close_tab': lambda ctx, args: _tab_command(ctx, args, 'close'),
    'refresh': _refresh,
    'approve': _approve,
}


def _call_tool(ctx: api.Context, params: dict) -> dict:
    name = params.get('name')
    if name not in HANDLERS:
        raise _RpcError(-32602, f'unknown tool {name!r}')
    try:
        result = HANDLERS[name](ctx, params.get('arguments') or {})
    except (ToolError, *TOOL_ERRORS) as error:
        return {'content': [{'type': 'text', 'text': f'{type(error).__name__}: {error}'}], 'isError': True}
    text = result if isinstance(result, str) else json.dumps(result, indent=1, ensure_ascii=False)
    return {'content': [{'type': 'text', 'text': text}]}


# JSON-RPC


class _RpcError(Exception):
    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code


def _initialize(params: dict) -> dict:
    asked = params.get('protocolVersion')
    return {
        'protocolVersion': asked if asked in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0],
        # listChanged: true — the tool list and instructions change with the editor's version; a client that
        # initialized against an older build should re-fetch tools/list after an editor restart instead of
        # working from a stale cache (e.g. missing a new set_setting key).
        'capabilities': {'tools': {'listChanged': True}},
        'serverInfo': SERVER_INFO,
        'instructions': INSTRUCTIONS,
    }


def _list_tools() -> dict:
    return {'tools': [{'name': name, 'description': text, 'inputSchema': schema} for name, (text, schema) in TOOLS.items()]}


def handle(ctx: api.Context, message) -> dict | None:
    """The answer to one JSON-RPC message, or None for a notification (which gets no answer)."""
    if not isinstance(message, dict) or message.get('jsonrpc') != '2.0' or 'method' not in message:
        return {'jsonrpc': '2.0', 'id': None, 'error': {'code': -32600, 'message': 'invalid request'}}
    if 'id' not in message:
        return None
    method, params = message['method'], message.get('params') or {}
    try:
        if method == 'initialize':
            result = _initialize(params)
        elif method == 'ping':
            result = {}
        elif method == 'tools/list':
            result = _list_tools()
        elif method == 'tools/call':
            result = _call_tool(ctx, params)
        else:
            raise _RpcError(-32601, f'no method {method!r}')
    except _RpcError as error:
        return {'jsonrpc': '2.0', 'id': message['id'], 'error': {'code': error.code, 'message': str(error)}}
    return {'jsonrpc': '2.0', 'id': message['id'], 'result': result}
