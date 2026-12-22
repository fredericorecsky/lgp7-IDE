"""The MCP side: any MCP client (an LLM tool or assistant) as one more client of the API, over JSON-RPC.

Like the browser UI, it only calls api.py: same path checks, same refusals. It reads (worktrees, folders, git
status, files, diffs), reads what the UI publishes (open tabs, selection, unsaved text, notes), and opens or closes
tabs in the UI. It has no tool that writes a file or git: saving, creating, staging and committing stay with the
user. Transport (POST /mcp, bearer token) is the server's job; this module turns one JSON-RPC message into its answer.
"""

import difflib
import json

from editor import __version__, api
from editor.files import NotText
from editor.git import GitError
from editor.paths import PathRefused
from editor.session import MAX_REPLY

SERVER_INFO = {'name': 'lgp7-ide', 'version': __version__}
PROTOCOL_VERSIONS = ('2025-06-18', '2025-03-26', '2024-11-05')
INSTRUCTIONS = (
    "The user's local code editor. editor_view says which worktree, tabs, file and selection the user has in front "
    'of them, and which tabs have unsaved changes (unsaved_changes shows them). Notes are remarks the user left on '
    'lines for you. They are a queue, not a log: list_notes, handle each one, then clear_notes for the handled ids '
    'in the same turn — a read note is never left behind. You can leave notes back with add_note (hard limits: 50 on '
    'one file, 100 without a file per worktree) and answer one with reply_note (read-only for the user; max 500 '
    'characters — 200, plain text, on a note on code lines, whose reply shows inside the code widget). '
    'plugin_problems lists what the editor\'s '
    'plugins found (syntax errors, lint), also in unsaved text; plugin_status says which plugins work; '
    'worktree_info gives a worktree\'s place (main or linked worktree, and where the main is), branch, upstream, recent commits, pull request and the commit identity. You can open or close '
    'tabs in the editor; saving, creating files, staging and committing are the user\'s, not available here.'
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
    'list_notes': ('Notes the user left for you, oldest first. They are a queue: handle each, then clear_notes in the same turn.', _schema()),
    'clear_notes': (
        'Clear notes once handled: call with the handled ids (or all) in the same turn as you read them. Never clear a note you have not handled.',
        _schema({'ids': {'type': 'array', 'items': {'type': 'integer'}, 'description': 'Which; all when left out.'}}),
    ),
    'add_note': (
        "Leave a note for the user, as they would from the editor: on a file's lines, a whole file, or the worktree "
        'itself. Hard limits: at most 50 notes on one file, 100 without a file per worktree.',
        _schema(
            {
                'worktree': WORKTREE,
                'path': {**PATH, 'description': "A file; '' or left out for the worktree itself."},
                'on': {'type': 'string', 'enum': ['file', 'diff', 'info'], 'description': "Where the note is shown; 'file' when left out."},
                'from_line': {'type': 'integer', 'minimum': 1},
                'to_line': {'type': 'integer', 'minimum': 1},
                'quote': {'type': 'string', 'description': 'The quoted lines, when the note is on lines.'},
                'text': {'type': 'string', 'description': 'The note.'},
            },
            ('worktree', 'text'),
        ),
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
    return ctx.session.notes()


def _clear_notes(ctx: api.Context, args: dict) -> dict:
    return {'cleared': ctx.session.clear_notes(args.get('ids'))}


def _add_note(ctx: api.Context, args: dict) -> dict:
    """The model leaves a note for the user, through the same checks as the page's own notes."""
    name = args['worktree']
    api.worktree_dir(ctx.worktrees, name)  # refuses an unknown worktree
    text = str(args['text']).strip()
    if not text:
        raise ValueError('a note needs text')
    note = {
        'worktree': name,
        'path': args.get('path') or '',
        'from_line': args.get('from_line'),
        'to_line': args.get('to_line'),
        'quote': args.get('quote'),
        'text': text,
    }
    on = args.get('on') if args.get('on') in ('diff', 'info') else 'file'
    note['on'] = 'worktree' if not note['path'] else on
    return {'id': ctx.session.add_note(note)}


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


HANDLERS = {
    'editor_view': _editor_view,
    'unsaved_changes': _unsaved_changes,
    'list_notes': _list_notes,
    'clear_notes': _clear_notes,
    'add_note': _add_note,
    'reply_note': _reply_note,
    'plugin_problems': _plugin_problems,
    'plugin_status': lambda ctx, args: {'plugins': ctx.plugins.statuses() if ctx.plugins else [], 'log': ctx.plugins.log() if ctx.plugins else []},
    'worktree_info': lambda ctx, args: api.get_worktree(ctx, {'w': args.get('worktree') or _view(ctx)['worktree']}),
    'list_worktrees': _list_worktrees,
    'list_folder': _list_folder,
    'git_status': _git_status,
    'read_file': _read_file,
    'file_diff': _file_diff,
    'open_tab': lambda ctx, args: _tab_command(ctx, args, 'open'),
    'close_tab': lambda ctx, args: _tab_command(ctx, args, 'close'),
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
        'capabilities': {'tools': {'listChanged': False}},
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
