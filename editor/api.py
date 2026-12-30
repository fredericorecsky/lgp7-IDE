"""The editor's API: request parameters in, service calls, answers out. No HTTP and no disk access here.

This is the contract every client builds on (the browser UI today, any other client tomorrow): plain data in and
out, nothing about how it is shown. Every function takes the context and the query parameters (and a body for
writes) and returns what to send:

    GET  /api/worktrees?refresh=1       -> {worktrees: [name], default, version}     (refresh=1 searches the root again;
                                            default: the default_worktree setting as a picker name; version: __version__)
    GET  /api/tree?w=&path=              -> {entries: [{name, path, dir, ignored}]} (path '' is the top; ignored:
                                            git ignores it)
    GET  /api/status?w=                  -> {branch, changes: [{code, path}]}          (a plain folder: null, [])
    GET  /api/file?w=&path=              -> {kind: 'text', text, version, newline, language}
                                          | {kind: 'raw', type}                       (render it from /raw)
                                          | {kind: 'binary', reason}
    PUT  /api/file?w=&path=  {text, version} -> {version, text, problems}         (409 if changed on disk; 422
                                            {error, problems} when a plugin refuses; text: what was saved)
    PUT  /api/new-file?w=&path=  {text}  -> {version}                             (409 if it exists; makes folders)
    PUT  /api/new-folder?w=&path=        -> {created: path}                       (409 if it exists)
    PUT  /api/changed?w=&path=  {text}   -> {}                                    (unsaved text, for plugins:
                                            the file.changed event; nothing is written)
    GET  /api/diff?w=&path=              -> {rows: [...]}                           (HEAD against the working copy)
    PUT  /api/stage?w=&path=             -> {staged: path}                          (git add of that one file)
    PUT  /api/stage-tracked?w=           -> {}                                      (git add -u: every tracked change)
    PUT  /api/stage-all?w=               -> {}                                      (git add --all: new files too)
    PUT  /api/revert?w=&path=            -> {reverted: path}                        (the file back to HEAD; changes lost)
    PUT  /api/stash?w=&path=             -> {stashed: path, message}                (git stash push of that one file)
    PUT  /api/git-rm?w=&path=            -> {removed: path}                         (git rm; untracked files are unlinked)
    PUT  /api/git-ignore?w=&path=        -> {ignored: path, added}                 (append /path to the worktree's .gitignore)
    PUT  /api/git-mv?w=&path=&to=        -> {moved: path, to}                       (git mv to `to`, inside the worktree)
    GET  /api/worktree?w=                -> {worktree, kind: 'main' | 'linked' | 'folder',
                                            main_worktree: the main worktree's name (or path when outside the
                                            root) | null (linked worktrees only),
                                            branch, upstream: {name, ahead, behind} | null,
                                            commits: [{hash, subject, when}], pull_request: {source, number,
                                            title, state, url, draft, base, head, review, checks} | null,
                                            user: {author: {name, email}, committer: {name, email}} | null}
    PUT  /api/commit?w=  {message, only} -> {commit: short hash}                    (what is staged, hooks run; only:
                                            [paths] commits just those, leaving the rest staged)
    PUT  /api/view  {worktree, tabs, active, selection, unsaved} -> {}            (the UI publishes what it shows)
    PUT  /api/notes  {worktree, path, on, from_line, to_line, quote, text, title?, steps?, markdown?, type?, state?,
                      replace?} -> {id}                                                 (a note for another client; on: 'file',
                                            'diff' or 'info' (the file's Info view); path '': on the worktree; type:
                                            'note' (the queue, the default), 'runbook' (steps under title or
                                            markdown — a Markdown entity, frontmatter type: ops.runbook), or
                                            'context' (plain text, the worktree's state, with state open/done);
                                            replace: a note id to replace in the same call; a plain note with
                                            quote but no from_line (a preview's selection) is anchored to the
                                            file's lines by finding the quote in the text)
    GET  /api/notes?w=&ids=&types=       -> {notes: [...]}                          (the worktree's notes as summaries,
                                            oldest first: id, type, placement, title/preview, state, updated, and a
                                            runbook's steps as [{n, done}] — no full text, no step results;
                                            ids: only these ids; types: only these types)
    GET  /api/note?id=                   -> the note in full                          (its text, and a runbook's steps
                                            [{n, text, command, done, result}] parsed from the Markdown)
    PUT  /api/note?id=  {text, title?, steps?, state?} -> {}                        (a note's new text / runbook Markdown;
                                            state: a context's open/done; the old state is kept in note_versions)
    PUT  /api/note-state?id=  {state}    -> {id, state, updated}                     (a context note's state — closing it
                                            without deleting it)
    PUT  /api/note-step?id=  {step, done?, result?} -> {step}                       (one runbook step: tick it and/or
                                            paste its output; step is 1-based among the Markdown's code blocks)
    PUT  /api/note-delete?id=            -> {}                                    (the UI's delete of one note, any type)
    PUT  /api/delete?w=&path=&recursive= -> {deleted: path}                         (a file, a link, or with
                                            recursive=1 a folder and everything in it; never the worktree)
    GET  /api/commands?after=            -> {commands: [{seq, action, ...}], last}  (waits up to 25 s; notify: a plugin's
                                            notification {title, text}; action
                                            open/close a tab, problems of a file, a file's unsaved text checked,
                                            plugins' status changed)
    GET  /api/stream                  -> an SSE stream (text/event-stream), one per page, held open: every event pushed
                                            as `data: {json}` — kind 'term' {id, chunk (base64), at, alive} is
                                            terminal output/death, kind 'command' is a /api/commands entry; `: ping`
                                            comments keep it alive. The bus (editor/bus.py) fans events out to all
                                            open streams
    GET  /api/problems?w=&path=          -> {problems: [{plugin, line, column, end_line, end_column, message,
                                            severity}]}
    GET  /api/plugins                    -> {plugins: [{name, enabled, status, message, description, user}],
                                            log: [{at, plugin, message}]}  (every plugin in plugins_user/ and
                                            plugins/; status off when not enabled; user: from plugins_user/)
    PUT  /api/plugins  {name, enabled}   -> the same                                (loads or drops it now and stores
                                            [plugins] enabled in settings.user.toml)
    GET  /api/appearance                 -> {values: {key: value}, choices: {key: [value]}, labels: {value: label}}
    PUT  /api/appearance  {key: value}   -> {values}                              (written to settings.user.toml)
    GET  /api/agent-settings             -> {agent_cli, choices, agent_name}         (the harness binary in effect, the
                                            dropdown's choices: auto, known CLIs on PATH, agent_cli_paths; and the
                                            agent's chat nickname)
    PUT  /api/agent-settings  {agent_cli?, agent_name?} -> the same              (agent_cli also in memory, no restart,
                                            both as top-level keys of settings.user.toml; "auto" = first of vibe/claude)
    GET  /api/setup                      -> {configured, home, root}                 (configured: settings.user.toml
                                            exists; root: the worktrees' root, null before the first run's choice)
    GET  /api/setup/folders?path=        -> {path, parent, folders: [{name, path}]} (the folders of an absolute
                                            path, home when empty, for choosing a root; names only, never files)
    PUT  /api/setup  {root}              -> {worktrees}                             (first run only: writes
                                            settings.user.toml with roots = [root] and searches it)
    PUT  /api/root  {root}               -> {worktrees}                             (the root changed: first of
                                            roots in settings.user.toml, searched at once)
    GET  /api/shortcuts                  -> {shortcuts: {action: shortcut}, actions: {action: description},
                                            worktree_shortcuts: {combination: worktree}}
    PUT  /api/shortcut  {action, shortcut} -> {shortcuts}   (one [shortcuts] key of settings.user.toml; "" removes)
    PUT  /api/worktree-shortcut  {combination, name, old?} -> {worktree_shortcuts}  (one [worktree_shortcuts] key;
                                            empty name removes; old: the combination before an edit)
    PUT  /api/term  {worktree, fresh?} -> {id}                                   (the worktree's terminal: the one running
                                            there, else a new shell in a PTY, cwd = the worktree; fresh: 1 for a
                                            terminal of its own, never shared)
    GET  /api/terms               -> {terms: [{id, pid, cwd, alive, cols, rows}]}  (every terminal, oldest first)
    GET  /api/term/info?id=       -> {id, pid, cwd, alive, cols, rows, env, os}   (one terminal's connection facts)
    PUT  /api/term/input  {id, data} (data: base64 keystrokes) -> {}
    GET  /api/term/output?id=&after=&wait= -> {chunk: base64, at, alive}     (long poll on the PTY's output;
                                            wait: seconds to wait for output, default 25; after beyond the end
                                            answers at once with an empty chunk and the current `at` — the probe)
    PUT  /api/term/resize  {id, cols, rows} -> {}                                (TIOCSWINSZ on the PTY)
    PUT  /api/term/kill  {id} -> {}                                              (end the shell; closing a tab only detaches)
    PUT  /api/note-term  {worktree, note_id} -> {id, fresh}                        (a runbook note's terminal: the mapped live
                                            one, else a fresh PTY mapped to the note; killed when the note is cleared)
    PUT  /api/file-term  {worktree, path} -> {id}                                 (a runbook file tab's terminal: one per
                                            worktree+path while the server runs, re-attached on reopen)
    GET  /api/actions?w=&path=           -> {actions: [{plugin, name, label}]}     (the selection menu's plugin actions)
    PUT  /api/action?w=&path=  {plugin, name, text, from_line, to_line} -> {text}  (the action on the unsaved text:
                                            the new text, null when nothing changes; nothing is written)
    GET  /api/file-info?w=&path=         -> {general: [section], plugins: [section with plugin], problems: [...]}
                                            (the Info view; a section is {title, rows: [[key, value]], text})
    GET  /api/table?w=&path=&limit=      -> {columns: [{name, type}], rows: [[value]], total, note}   (the file's first
                                            `limit` rows, from the plugin that tables it — a data tab view; 404 when
                                            no plugin tables this file)
    GET  /api/blame?w=&path=             -> {lines: [{line, text, hash, date, summary}]}  (the working copy; hash
                                            None for lines not committed yet)
    GET  /raw?w=&path=                   -> the file's bytes, for the types files.RENDERABLE lists
    GET  /preview/markdown?w=&path=&full=1 -> an HTML page (full=1: the whole tab, content uses all the width);
                                            a click on a worktree link posts {type: 'open', path}
                                            to the parent window
    GET  /api/doc?name=                  -> {name, title, path, html, docs: [{name, title, path}]}  (one of DOCS,
                                            the editor's own documents, as HTML for the page; raw HTML left out)
"""

import base64
import json
import re
import threading
from dataclasses import dataclass
from pathlib import Path

from editor import __version__, agent, appearance, diff, fileinfo, files, git, markdown_render, shortcuts, tree
from editor.languages import language_of
from editor.paths import PathRefused, resolve_in, worktree_dir, worktree_name_of
from editor.plugin_api import FileInfo
from editor.plugins import Plugins
from editor.session import MAX_STEP_RESULT, Session
from editor.term import Terminals
from editor import settings as settings_module
from editor.settings import Settings
from editor.worktrees import Worktrees

PROJECT_DIR = Path(__file__).resolve().parent.parent
# The editor's own documents the page can show (Worktree → Help), in the order of its pivot row.
DOCS = {
    'help': ('docs/help.md', 'Help'),
    'quickstart': ('QUICKSTART.md', 'Quickstart'),
    'plugins': ('docs/plugins.md', 'Plugins'),
    'mcp': ('docs/mcp.md', 'MCP'),
    'design': ('DESIGN.md', 'Design'),
    'guidelines': ('GUIDELINES.md', 'Guidelines'),
    'opensource': ('docs/opensource.md', 'Open source'),
}


@dataclass(frozen=True)
class Context:
    settings: Settings
    worktrees: Worktrees
    session: Session | None = None
    mcp_token: str = ''  # what an MCP client must send as its bearer token
    plugins: Plugins | None = None
    terms: 'Terminals | None' = None  # the PTYs behind terminal tabs
    bus: 'Bus | None' = None  # the pub/sub behind GET /api/stream (the page's one SSE stream)


class SaveRefused(Exception):
    """A plugin found errors in the text to save; nothing was written."""

    def __init__(self, problems: list[dict]):
        super().__init__(f'not saved: {len(problems)} problem(s) found by plugins')
        self.details = {'problems': problems}


def _target(ctx: Context, params: dict) -> tuple[Path, Path]:
    """The worktree folder and the resolved path the parameters name."""
    base = worktree_dir(ctx.worktrees, params['w'])
    return base, resolve_in(base, params.get('path', ''))


def _file_info(ctx: Context, worktree: str, base: Path, path: Path, text: str = '') -> FileInfo:
    """What plugins know about a file."""
    relative = path.relative_to(base).as_posix()
    view = ctx.session.view() if ctx.session else None
    shown = bool(view) and view['worktree'] == worktree and f'file:{relative}' in view['tabs']
    return FileInfo(worktree, relative, path, language_of(relative, text), shown)


def _emit(ctx: Context, name: str, file: FileInfo | None = None, **data) -> None:
    if ctx.plugins:
        ctx.plugins.emit(name, file, **data)


def get_worktrees(ctx: Context, params: dict) -> dict:
    names = ctx.worktrees.refresh() if params.get('refresh') == '1' else ctx.worktrees.names
    # The default_worktree setting (a name or an absolute path), resolved to a picker name for the page to select
    # when the browser has no worktree pinned; "" when unset or unknown. Read live from the settings files, so
    # an MCP set_setting applies without a restart.
    default = worktree_name_of(ctx.worktrees, settings_module.read_scalar('default_worktree', '') or '') or ''
    return {'worktrees': names, 'default': default, 'version': __version__}


def get_tree(ctx: Context, params: dict) -> dict:
    base, folder = _target(ctx, params)
    entries = tree.list_folder(folder, base)
    ignored = set() if params['w'] in ctx.worktrees.directories else git.ignored(base, [entry['path'] for entry in entries])
    for entry in entries:
        entry['ignored'] = entry['path'] in ignored
    return {'entries': entries}


def get_status(ctx: Context, params: dict) -> dict:
    base = worktree_dir(ctx.worktrees, params['w'])
    if params['w'] in ctx.worktrees.directories:
        return {'branch': None, 'changes': []}
    branch = git.branch(base)
    _emit(ctx, 'git.status', worktree=params['w'], folder=base, branch=branch)
    return {'branch': branch, 'changes': git.changes(base)}


def _main_worktree_name(ctx: Context, main: Path) -> str:
    """The main worktree's name as the root lists it ('.' for the root itself), or its absolute path when it sits
    outside the root."""
    resolved = main.resolve()
    root = ctx.worktrees.root.resolve() if ctx.worktrees.root else None
    if root is not None:
        if resolved == root:
            return '.'
        if root in resolved.parents:
            return resolved.relative_to(root).as_posix()
    return str(main)


def get_worktree(ctx: Context, params: dict) -> dict:
    """What is known of a worktree beyond its files: git's view of its branch and of its place among the repository's
    worktrees, and plugins' (the pull request)."""
    base = worktree_dir(ctx.worktrees, params['w'])
    info = {'worktree': params['w'], 'kind': 'folder', 'main_worktree': None, 'branch': None, 'upstream': None, 'commits': [], 'pull_request': None, 'user': None}
    if params['w'] in ctx.worktrees.directories:
        return info
    place = git.worktree_place(base)
    if place:
        info['kind'] = place['kind']
        if place['kind'] == 'linked':
            info['main_worktree'] = _main_worktree_name(ctx, Path(place['main']))
    info.update(branch=git.branch(base), upstream=git.upstream(base), commits=git.recent_commits(base), user=git.identity(base))
    if ctx.plugins:
        info['pull_request'] = ctx.plugins.pull_request(params['w'])
    return info


def get_file(ctx: Context, params: dict) -> dict:
    base, path = _target(ctx, params)
    try:
        file = files.read_text(path, ctx.settings.max_text_bytes)
        info = _file_info(ctx, params['w'], base, path, file['text'])
        _emit(ctx, 'file.read', info)
        return {'kind': 'text', **file, 'language': info.language}
    except files.NotText as reason:
        info = _file_info(ctx, params['w'], base, path)
        table = ctx.plugins.offers_table(info) if ctx.plugins else False
        content_type = files.renderable_type(path)
        if content_type:
            return {'kind': 'raw', 'type': content_type, 'table': table}
        return {'kind': 'binary', 'reason': str(reason), 'table': table}


def put_file(ctx: Context, params: dict, body: dict) -> dict:
    base, path = _target(ctx, params)
    text, problems = body['text'], []
    info = _file_info(ctx, params['w'], base, path, text)
    if ctx.plugins:
        text, problems = ctx.plugins.before_save(info, text)
        if any(problem['severity'] == 'error' for problem in problems):
            raise SaveRefused(problems)
    version = files.write_text(path, text, body['version'])
    _emit(ctx, 'file.saved', info)
    return {'version': version, 'text': text, 'problems': problems}


def put_changed(ctx: Context, params: dict, body: dict) -> dict:
    base, path = _target(ctx, params)
    text = body['text']
    _emit(ctx, 'file.changed', _file_info(ctx, params['w'], base, path, text), text=text)
    return {}


def put_new_file(ctx: Context, params: dict, body: dict) -> dict:
    base, path = _target(ctx, params)
    version = files.create_text(path, body['text'])
    _emit(ctx, 'file.created', _file_info(ctx, params['w'], base, path, body['text']))
    return {'version': version}


def put_new_folder(ctx: Context, params: dict) -> dict:
    base, path = _target(ctx, params)
    files.create_folder(path)
    relative = path.relative_to(base).as_posix()
    _emit(ctx, 'folder.created', worktree=params['w'], path=relative)
    return {'created': relative}


def get_diff(ctx: Context, params: dict) -> dict:
    base, path = _target(ctx, params)
    relative = path.relative_to(base).as_posix()
    old = (git.head_version(base, relative) or b'').decode('utf-8', errors='replace')
    new = path.read_bytes().decode('utf-8', errors='replace') if path.is_file() else ''
    answer = {'rows': diff.side_by_side(old, new), 'language': language_of(relative, new)}
    # Both sides' full text, for syntax highlighting in the page — omitted when over the text size cap, the page
    # then renders the plain table.
    if len(old) <= ctx.settings.max_text_bytes and len(new) <= ctx.settings.max_text_bytes:
        answer['old'] = old
        answer['new'] = new
    return answer


def put_stage(ctx: Context, params: dict) -> dict:
    base, path = _target(ctx, params)
    relative = path.relative_to(base).as_posix()
    git.stage(base, relative)
    _emit(ctx, 'git.staged', _file_info(ctx, params['w'], base, path))
    return {'staged': relative}


def put_revert(ctx: Context, params: dict) -> dict:
    base, path = _target(ctx, params)
    relative = path.relative_to(base).as_posix()
    git.revert(base, relative)
    _emit(ctx, 'git.reverted', _file_info(ctx, params['w'], base, path))
    return {'reverted': relative}


def put_stash(ctx: Context, params: dict) -> dict:
    base, path = _target(ctx, params)
    relative = path.relative_to(base).as_posix()
    message = git.stash(base, relative)
    _emit(ctx, 'git.stashed', _file_info(ctx, params['w'], base, path))
    return {'stashed': relative, 'message': message}


def put_git_rm(ctx: Context, params: dict) -> dict:
    """git rm: the file out of the index and off disk (an untracked file is just unlinked)."""
    base, path = _target(ctx, params)
    relative = path.relative_to(base).as_posix()
    git.rm(base, relative)
    _emit(ctx, 'git.removed', _file_info(ctx, params['w'], base, path))
    return {'removed': relative}


def put_git_ignore(ctx: Context, params: dict) -> dict:
    """Append /<path> to the worktree's .gitignore unless already there."""
    base, path = _target(ctx, params)
    relative = path.relative_to(base).as_posix()
    added = git.ignore(base, relative)
    _emit(ctx, 'git.ignored', _file_info(ctx, params['w'], base, path))
    return {'ignored': relative, 'added': added}


def put_git_mv(ctx: Context, params: dict) -> dict:
    """git mv the file to params['to'] (resolved inside the worktree); a plain move when untracked."""
    base, path = _target(ctx, params)
    relative = path.relative_to(base).as_posix()
    new_path = resolve_in(base, params['to'])
    new_relative = new_path.relative_to(base).as_posix()
    git.mv(base, relative, new_relative)
    _emit(ctx, 'git.moved', _file_info(ctx, params['w'], base, new_path))
    return {'moved': relative, 'to': new_relative}


def put_stage_tracked(ctx: Context, params: dict) -> dict:
    base = worktree_dir(ctx.worktrees, params['w'])
    git.stage_tracked(base)
    _emit(ctx, 'git.staged', worktree=params['w'], tracked=True)
    return {}


def put_stage_all(ctx: Context, params: dict) -> dict:
    base = worktree_dir(ctx.worktrees, params['w'])
    git.stage_all(base)
    _emit(ctx, 'git.staged', worktree=params['w'], all=True)
    return {}


def put_commit(ctx: Context, params: dict, body: dict) -> dict:
    base = worktree_dir(ctx.worktrees, params['w'])
    only = [resolve_in(base, path).relative_to(base).as_posix() for path in body.get('only') or []]
    commit = git.commit(base, body['message'], only)
    _emit(ctx, 'git.committed', worktree=params['w'], commit=commit)
    return {'commit': commit}


def put_view(ctx: Context, params: dict, body: dict) -> dict:
    view = {
        'worktree': body['worktree'],
        'tabs': list(body['tabs']),
        'active': body['active'],
        'selection': body['selection'],
        'unsaved': dict(body['unsaved']),
    }
    ctx.session.publish_view(view)
    _emit(ctx, 'view.changed', **view)
    return {}


def _words(line: str) -> list[str]:
    return re.findall(r'\w+', line.lower())


def _subsequence(needle: list[str], hay: list[str]) -> bool:
    it = iter(hay)
    return all(word in it for word in needle)


def _quote_span(base: Path, relative: str, quote: str, max_bytes: int) -> tuple[int, int] | None:
    """The quote's span as the file's 1-based lines: the first source line holding the quote's first line and the
    last holding its last, compared word by word — rendered Markdown loses its syntax characters (`**bold**` reads
    "bold"), so a plain substring search would miss. None when the file is not readable text or nothing matches;
    a selection spanning blocks still anchors, through its first and last line."""
    try:
        text = files.read_text(resolve_in(base, relative), max_bytes)['text']
    except (OSError, PathRefused, files.NotText):
        return None
    wanted = [line for line in quote.splitlines() if line.strip()]
    first, last = _words(wanted[0]) if wanted else [], _words(wanted[-1]) if wanted else []
    if not first or not last:
        return None
    source = text.splitlines()
    from_line = next((i + 1 for i, line in enumerate(source) if _subsequence(first, _words(line))), None)
    to_line = next((i + 1 for i in range(len(source) - 1, -1, -1) if _subsequence(last, _words(source[i]))), None)
    if from_line is None or to_line is None or to_line < from_line:
        return None
    return from_line, to_line


def put_note(ctx: Context, params: dict, body: dict) -> dict:
    worktree_dir(ctx.worktrees, body['worktree'])
    note = {key: body[key] for key in ('worktree', 'path', 'from_line', 'to_line', 'quote', 'text')}
    on = body.get('on') if body.get('on') in ('diff', 'info') else 'file'
    note['on'] = 'worktree' if not note['path'] else on
    # A plain note with a quote but no lines (a Markdown preview's selection): anchor it to the file's lines.
    if note['path'] and note['quote'] and not note['from_line'] \
            and body.get('steps') is None and body.get('markdown') is None and body.get('type') != 'context':
        span = _quote_span(worktree_dir(ctx.worktrees, note['worktree']), note['path'], str(note['quote']), ctx.settings.max_text_bytes)
        if span:
            note['from_line'], note['to_line'] = span
    if body.get('steps') is not None:
        note['steps'] = body['steps']
        note['title'] = body.get('title') or ''
    if body.get('markdown') is not None:  # a runbook as a Markdown entity (frontmatter type: ops.runbook)
        note['markdown'] = body['markdown']
    if body.get('type'):
        note['type'] = body['type']
    if body.get('state'):  # a context's state (open/done)
        note['state'] = body['state']
    return {'id': ctx.session.add_note(note, replace=body.get('replace'))}


def get_notes(ctx: Context, params: dict) -> dict:
    """The worktree's notes as summaries — the light list (no full text, no step results; a runbook's steps are
    just n/done). ids: only these ids (comma-separated); types: only these note types. GET /api/note?id= for one in full."""
    worktree_dir(ctx.worktrees, params['w'])
    types = tuple(t for t in params.get('types', '').split(',') if t) or None
    summaries = [s for s in ctx.session.summaries(types) if s['worktree'] == params['w']]
    if params.get('ids'):
        wanted = {int(i) for i in params['ids'].split(',')}
        summaries = [s for s in summaries if s['id'] in wanted]
    return {'notes': summaries}


def get_note(ctx: Context, params: dict) -> dict:
    """One note in full: its text, and a runbook's steps merged with their state (numbered from 1)."""
    note = ctx.session.full_note(int(params['id']))
    if note.get('steps'):
        note['steps'] = [{'n': index + 1, **step} for index, step in enumerate(note['steps'])]
    return note


def put_note_edit(ctx: Context, params: dict, body: dict) -> dict:
    text = body['text'].strip()
    if not text and body.get('steps') is None:
        raise ValueError('a note needs text')
    ctx.session.edit_note(int(params['id']), text, title=body.get('title'), steps=body.get('steps'), state=body.get('state'))
    return {}


def put_note_state(ctx: Context, params: dict, body: dict) -> dict:
    """A context note's state (open/done) — how a context is closed without deleting it."""
    return ctx.session.set_note_state(int(params['id']), body['state'])


def put_note_step(ctx: Context, params: dict, body: dict) -> dict:
    """One step of a checklist note: {step (1-based), done?, result?} — the user pastes the output or ticks it."""
    return {'step': ctx.session.set_step(int(params['id']), int(body['step']), done=body.get('done'), result=body.get('result'))}


def put_note_vars(ctx: Context, params: dict, body: dict) -> dict:
    """A runbook's variable values: {values: {name: value}, save?} — kept with the note's state; save: true also
    rewrites the frontmatter's vars: block ("save as defaults"). Answers the note in full."""
    values = body.get('values')
    if not isinstance(values, dict):
        raise ValueError('values is an object of variable names to values')
    return ctx.session.set_note_vars(int(params['id']), values, save=bool(body.get('save')))


def put_note_delete(ctx: Context, params: dict) -> dict:
    """The UI's Delete: one note by id, whatever its type (a queue sweep — clear_notes — refuses those)."""
    ctx.session.delete_note(int(params['id']))
    return {}


def put_delete(ctx: Context, params: dict) -> dict:
    base, path = _target(ctx, params)
    relative = path.relative_to(base).as_posix()
    link = base / params['path']
    folder = files.delete_path(base, link if link.is_symlink() else path, params.get('recursive') == '1')
    _emit(ctx, 'path.deleted', worktree=params['w'], path=relative, folder=folder)
    return {'deleted': relative}


def get_commands(ctx: Context, params: dict) -> dict:
    return ctx.session.commands_after(int(params['after']))


def get_problems(ctx: Context, params: dict) -> dict:
    base, path = _target(ctx, params)
    if not ctx.plugins:
        return {'problems': []}
    return {'problems': ctx.plugins.problems(params['w'], path.relative_to(base).as_posix())}


def get_plugins(ctx: Context, params: dict) -> dict:
    if not ctx.plugins:
        return {'plugins': [], 'log': []}
    return {'plugins': ctx.plugins.catalogue(), 'log': ctx.plugins.log()}


def put_plugins(ctx: Context, params: dict, body: dict) -> dict:
    """Turn one plugin (shipped or the user's own in plugins_user/) on or off, now and in settings.user.toml."""
    if not ctx.plugins:
        raise ValueError('plugins are not running')
    ctx.plugins.set_enabled(str(body['name']), bool(body['enabled']))
    settings_module.write_plugins_enabled(ctx.plugins.enabled())
    return get_plugins(ctx, params)


def get_appearance(ctx: Context, params: dict) -> dict:
    return {'values': appearance.read(), 'choices': appearance.CHOICES, 'labels': appearance.LABELS}


def put_appearance(ctx: Context, params: dict, body: dict) -> dict:
    return {'values': appearance.write(body)}


def get_agent_settings(ctx: Context, params: dict) -> dict:
    """The Agent CLI page's settings: the harness binary in effect (`agent_cli`) with the dropdown's `choices`, and
    the agent's nickname (`agent_name`, read live from the settings files)."""
    return {'agent_cli': agent.agent_cli_value(ctx.settings),
            'choices': agent.cli_choices(ctx.settings),
            'agent_name': settings_module.read_scalar('agent_name', 'agent') or 'agent',
            'agent_permission': agent.agent_permission_value(ctx.settings),
            'permissions': list(agent.PERMISSIONS),
            'agent_model': ctx.settings.agent_model,
            'agent_mcp': appearance.read().get('agent_mcp', 'on')}


def put_agent_settings(ctx: Context, params: dict, body: dict) -> dict:
    """Set agent_cli, agent_name and/or agent_permission. agent_cli and agent_permission also apply in memory, so
    the next run uses them without a restart; all are written to settings.user.toml. 'auto' picks the first of
    vibe/claude on PATH."""
    answer = get_agent_settings(ctx, params)
    if 'agent_permission' in body:
        value = str(body['agent_permission'] or '').strip()
        if value not in agent.PERMISSIONS:
            raise ValueError(f'agent_permission is one of: {", ".join(agent.PERMISSIONS)}')
        settings_module.write_scalar('agent_permission', value)
        agent.set_agent_permission(value)
        answer['agent_permission'] = value
    if 'agent_cli' in body:
        value = str(body['agent_cli'] or '').strip()
        if not value or len(value) > 200 or any(char in value for char in '\x00\n\r'):
            raise ValueError('agent_cli is a binary name or a path (auto, vibe, claude, /usr/bin/…), up to 200 characters')
        settings_module.write_agent_cli(value)
        agent.set_agent_cli(value)
        answer['agent_cli'] = value
        answer['choices'] = agent.cli_choices(ctx.settings)
    if 'agent_name' in body:
        value = str(body['agent_name'] or '').strip()
        if not value or len(value) > 50 or any(char in value for char in '\x00\n\r'):
            raise ValueError('agent_name is a short label for the chat, up to 50 characters')
        settings_module.write_scalar('agent_name', value)
        answer['agent_name'] = value
    return answer


def get_setup(ctx: Context, params: dict) -> dict:
    root = ctx.worktrees.root if ctx and ctx.worktrees else None
    return {'configured': settings_module.configured(), 'home': str(Path.home()), 'root': str(root) if root else None}


def _first_run_only() -> None:
    if settings_module.configured():
        raise FileExistsError('the editor is set up: settings.user.toml exists')


def get_setup_folders(ctx: Context, params: dict) -> dict:
    """The folders of a folder, for choosing the root (first run, or a change). Folders only, hidden ones left out."""
    folder = Path(params.get('path') or Path.home()).expanduser().resolve()
    if not folder.is_dir():
        raise FileNotFoundError(f'{folder} is not a folder')
    try:
        children = sorted((child for child in folder.iterdir() if child.is_dir() and not child.name.startswith('.')), key=lambda child: child.name.lower())
    except PermissionError:
        children = []
    return {
        'path': str(folder),
        'parent': str(folder.parent) if folder.parent != folder else None,
        'folders': [{'name': child.name, 'path': str(child)} for child in children],
    }


def put_setup(ctx: Context, params: dict, body: dict) -> dict:
    """The first run's choice: settings.user.toml written with it, and the worktrees searched there."""
    _first_run_only()
    root = Path(body['root']).expanduser().resolve()
    if not root.is_dir():
        raise FileNotFoundError(f'{root} is not a folder')
    settings_module.first_run_settings(root)
    return {'worktrees': ctx.worktrees.reroot(root)}


def put_root(ctx: Context, params: dict, body: dict) -> dict:
    """Another root for the worktrees, chosen in the page: stored, and searched at once."""
    root = Path(body['root']).expanduser().resolve()
    if not root.is_dir():
        raise FileNotFoundError(f'{root} is not a folder')
    settings_module.write_root(root)
    return {'worktrees': ctx.worktrees.reroot(root)}


def get_shortcuts(ctx: Context, params: dict) -> dict:
    return {'shortcuts': shortcuts.read(), 'actions': shortcuts.ACTIONS,
            'worktree_shortcuts': shortcuts.read_worktree_shortcuts(),
            'chrome_reserved': shortcuts.CHROME_RESERVED}  # the Shortcuts page warns when one is chosen


def put_shortcut(ctx: Context, params: dict, body: dict) -> dict:
    """Set one action's combination in [shortcuts] of settings.user.toml; "" removes it. Invalid combinations and
    unknown actions are refused."""
    action = body.get('action')
    if action not in shortcuts.ACTIONS:
        raise ValueError(f'unknown action {action!r}')
    combination = body.get('shortcut') or ''
    if combination and not shortcuts.SHORTCUT.fullmatch(combination):
        raise ValueError(f'not a shortcut: {combination!r}')
    settings_module.write_table_key('shortcuts', action, json.dumps(combination))
    return {'shortcuts': shortcuts.read()}


# Terminals (one shell in a PTY per worktree folder; local-only, like everything behind /api): spawn attaches to
# the running one, keystrokes in as base64, output out as a long poll, resize, kill.


# Attach-or-spawn for a note's terminal is a check-and-set on the note_terms mapping: one lock, one process.
_NOTE_TERM_LOCK = threading.Lock()


def put_term(ctx: Context, params: dict, body: dict) -> dict:
    base = worktree_dir(ctx.worktrees, body['worktree'])
    # fresh: a terminal of its own (a runbook's), not the worktree's shared one
    return {'id': ctx.terms.spawn(base, fresh=bool(body.get('fresh')))}


def put_note_term(ctx: Context, params: dict, body: dict) -> dict:
    """A runbook note's terminal, which persists while the note exists: the live one mapped to the note (db
    note_terms), else a fresh PTY mapped to it. After a server restart the mapping is stale and a fresh one is
    spawned. Clearing the note kills the terminal (Session.on_notes_removed)."""
    base = worktree_dir(ctx.worktrees, body['worktree'])
    note_id = int(body['note_id'])
    with _NOTE_TERM_LOCK:
        note = next((n for n in ctx.session.summaries() if n['id'] == note_id), None)
        if note is None or note['worktree'] != body['worktree']:
            raise FileNotFoundError(f'no note {note_id} on {body["worktree"]}')
        label = f'note {note_id}'
        term_id = ctx.session.note_term(note_id)
        if term_id is not None and ctx.terms.alive(term_id, label=label):  # a stale mapping must not alias another terminal
            return {'id': term_id, 'fresh': False}
        term_id = ctx.terms.spawn(base, fresh=True, label=label)
        ctx.session.set_note_term(note_id, term_id)
        return {'id': term_id, 'fresh': True}


def put_file_term(ctx: Context, params: dict, body: dict) -> dict:
    """A runbook file tab's terminal: one per (worktree, path) while the server runs — closing the tab or
    switching worktrees does not end it; reopening attaches to the same shell."""
    base = worktree_dir(ctx.worktrees, body['worktree'])
    path = body['path']
    _target(ctx, {'w': body['worktree'], 'path': path})  # the same path checks as reading the file
    return {'id': ctx.terms.attach_file_term(base, path, label=f'{body["worktree"]}/{path}')}


def put_term_input(ctx: Context, params: dict, body: dict) -> dict:
    ctx.terms.write(int(body['id']), base64.b64decode(body['data']))
    return {}


def put_term_paste(ctx: Context, params: dict, body: dict) -> dict:
    """Bracketed-paste a runbook step's command into its terminal: one block — nothing runs until the user presses
    Enter. With note+step (or worktree+path+step, for a runbook file) the next command that finishes in the
    terminal is captured as that step's result (see term_command_done)."""
    term_id = int(body['id'])
    text = str(body.get('text') or '')
    if not text or len(text) > 4096:
        raise ValueError('text is 1..4096 characters')
    values = body.get('values') if isinstance(body.get('values'), dict) else None
    if body.get('note') and body.get('step'):
        ctx.terms.link_step(term_id, text, note=int(body['note']), step=int(body['step']), values=values)
    elif body.get('worktree') and body.get('path') and body.get('step'):
        ctx.terms.link_step(term_id, text, worktree=str(body['worktree']), path=str(body['path']), step=int(body['step']), values=values)
    ctx.terms.paste(term_id, text)
    return {'ok': True}


def term_command_done(ctx: Context, term_id: int, exit_code: int, text: str, command: str | None, seconds: float,
                      pending: dict | None) -> None:
    """A pasted runbook step's command finished in its terminal (its OSC 133 D mark): the output becomes the step's
    result — done on exit 0, open otherwise — and the page gets a step_output command for the step's status line
    (running → exit N · Xs). A different command line than the pasted one is recorded as "ran as"."""
    if not pending:
        return
    result = text
    if pending.get('values'):
        used = ', '.join(f'{name}={value}' for name, value in pending['values'].items() if value)
        if used:
            result = f'vars: {used}\n{result}'  # which values the step ran with
    if command and pending.get('command') and command != pending['command']:
        result = f'ran as: {command}\n{result}'
    result = result[:MAX_STEP_RESULT]
    if pending.get('note') and ctx.session:
        try:
            ctx.session.set_step(int(pending['note']), int(pending['step']), done=exit_code == 0, result=result)
        except (KeyError, ValueError):
            pass  # the note went away mid-run: the page still gets the status line
    if ctx.bus is not None:
        event = {'kind': 'command', 'action': 'step_output', 'term': term_id, 'step': int(pending['step']),
                 'exit': exit_code, 'seconds': round(seconds, 1), 'ran_as': command, 'output': result}
        if pending.get('note'):
            event['note'] = int(pending['note'])
        else:
            event['worktree'] = pending.get('worktree')
            event['path'] = pending.get('path')
        ctx.bus.post(event)


def get_term_output(ctx: Context, params: dict) -> dict:
    wait = float(params['wait']) if 'wait' in params else None
    if wait is None:
        return ctx.terms.output_after(int(params['id']), int(params.get('after', 0)))
    return ctx.terms.output_after(int(params['id']), int(params.get('after', 0)), wait_sec=wait)


def put_term_resize(ctx: Context, params: dict, body: dict) -> dict:
    ctx.terms.resize(int(body['id']), int(body['cols']), int(body['rows']))
    return {}


def get_terms(ctx: Context, params: dict) -> dict:
    return {'terms': ctx.terms.list()}


def get_term_info(ctx: Context, params: dict) -> dict:
    return ctx.terms.info(int(params['id']))


def put_term_kill(ctx: Context, params: dict, body: dict) -> dict:
    ctx.terms.close(int(body['id']))
    return {}


def put_worktree_shortcut(ctx: Context, params: dict, body: dict) -> dict:
    """Set one [worktree_shortcuts] entry: {combination, name} writes it, an empty name removes it, and `old` (the
    combination before an edit) is removed too when it differs."""
    combination = (body.get('combination') or '').strip()
    name = body.get('name')
    old = (body.get('old') or '').strip()
    if old and old != combination:
        settings_module.write_table_key('worktree_shortcuts', old, None)
    if not name:
        target = combination or old
        if not target:
            raise ValueError('a combination is needed to remove one')
        settings_module.write_table_key('worktree_shortcuts', target, None)
    else:
        if not shortcuts.SHORTCUT.fullmatch(combination):
            raise ValueError(f'not a shortcut: {combination!r}')
        if not isinstance(name, str) or not name.strip():
            raise ValueError('a worktree name is needed')
        settings_module.write_table_key('worktree_shortcuts', combination, json.dumps(name.strip()))
    return {'worktree_shortcuts': shortcuts.read_worktree_shortcuts()}


def get_file_info(ctx: Context, params: dict) -> dict:
    """Everything known of one file: the file system's and git's facts, text statistics, and the plugins' sections."""
    base, path = _target(ctx, params)
    relative = path.relative_to(base).as_posix()
    general = [fileinfo.file_section(base, base / params['path'])]
    text = ''
    try:
        read = files.read_text(path, ctx.settings.max_text_bytes)
        text = read['text']
        general.append(fileinfo.text_section(text, read['newline']))
    except files.NotText:
        general.append(fileinfo.binary_section(path))
    tracked = False
    if params['w'] not in ctx.worktrees.directories:
        facts = git.file_facts(base, relative)
        tracked = bool(facts and facts['tracked'])
        found = fileinfo.git_section(base, relative, facts)
        if found:
            general.append(found)
    info = _file_info(ctx, params['w'], base, path, text)
    general[0]['rows'].insert(1, ['Language', info.language or '—'])
    plugins = ctx.plugins.file_info(info) if ctx.plugins else []
    problems = ctx.plugins.problems(params['w'], relative) if ctx.plugins else []
    return {'general': general, 'plugins': plugins, 'problems': problems, 'tracked': tracked}


def get_table(ctx: Context, params: dict) -> dict:
    """A file's first `limit` rows as a table, from the plugin that tables it (parquet): what a data tab shows."""
    base, path = _target(ctx, params)
    if not ctx.plugins:
        raise KeyError('no plugins')
    info = _file_info(ctx, params['w'], base, path)
    return ctx.plugins.table(info, int(params.get('limit', 200)))


def get_actions(ctx: Context, params: dict) -> dict:
    base, path = _target(ctx, params)
    if not ctx.plugins:
        return {'actions': []}
    return {'actions': ctx.plugins.actions(_file_info(ctx, params['w'], base, path))}


def put_action(ctx: Context, params: dict, body: dict) -> dict:
    base, path = _target(ctx, params)
    if not ctx.plugins:
        raise KeyError('no plugins')
    lines = (int(body['from_line']), int(body['to_line'])) if body.get('from_line') else None
    info = _file_info(ctx, params['w'], base, path, body['text'])
    return {'text': ctx.plugins.run_action(body['plugin'], body['name'], info, body['text'], lines)}


def get_blame(ctx: Context, params: dict) -> dict:
    base, path = _target(ctx, params)
    relative = path.relative_to(base).as_posix()
    lines = git.blame(base, relative)
    return {'lines': lines, 'language': language_of(relative, '\n'.join(entry['text'] for entry in lines))}


def get_raw(ctx: Context, params: dict) -> tuple[bytes, str]:
    _, path = _target(ctx, params)
    content_type = files.renderable_type(path)
    if content_type is None:
        raise files.NotText(f'{path.name} is not a type the editor serves raw')
    return path.read_bytes(), content_type


def get_doc(ctx: Context, params: dict) -> dict:
    name = params.get('name') or 'help'
    if name not in DOCS:
        raise FileNotFoundError(f'no document {name}')
    path, title = DOCS[name]
    html = markdown_render.render_doc((PROJECT_DIR / path).read_text(encoding='utf-8'), path)
    return {'name': name, 'title': title, 'path': path, 'html': html,
            'docs': [{'name': key, 'title': value[1], 'path': value[0]} for key, value in DOCS.items()]}


def post_agent_run(ctx: Context, params: dict, body: dict) -> dict:
    """Worktree → Agent CLI: one headless run of the agent CLI (vibe/claude -p) in the worktree."""
    return agent.run(ctx, body)


def post_agent_reset(ctx: Context, params: dict, body: dict) -> dict:
    """Forget the worktree's stored agent session: the next Agent CLI run starts a fresh one."""
    return agent.reset(ctx, body)


def put_agent_approve(ctx: Context, params: dict, body: dict) -> dict:
    """The editor page's answer to one agent permission prompt (its yes/no modal): resolve the parked MCP approve
    call. Refused when nothing is waiting (timed out or already answered)."""
    if not agent.answer_approval(int(body['id']), bool(body.get('allow'))):
        raise ValueError('no such pending approval (timed out or already answered)')
    return {'ok': True}


def get_markdown_preview(ctx: Context, params: dict) -> markdown_render.Page:
    base, path = _target(ctx, params)
    text = files.read_text(path, ctx.settings.max_text_bytes)['text']
    # full=1: the preview is the whole tab (not split with the editor) — the page uses all the width.
    return markdown_render.render_page(text, path.relative_to(base).as_posix(), root=base, worktree=params['w'],
                                        full=params.get('full') == '1')
