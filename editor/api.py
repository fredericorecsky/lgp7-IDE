"""The editor's API: request parameters in, service calls, answers out. No HTTP and no disk access here.

This is the contract every client builds on (the browser UI today, any other client tomorrow): plain data in and
out, nothing about how it is shown. Every function takes the context and the query parameters (and a body for
writes) and returns what to send:

    GET  /api/worktrees?refresh=1       -> {worktrees: [name]}                    (refresh=1 searches the root again)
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
    PUT  /api/notes  {worktree, path, on, from_line, to_line, quote, text} -> {id}   (a note for another client;
                                            on: 'file', 'diff' or 'info' (the file's Info view); path '': on
                                            the worktree)
    GET  /api/notes?w=                   -> {notes: [...]}                          (the worktree's notes, oldest first)
    PUT  /api/note?id=  {text}           -> {}                                      (a note's new text)
    PUT  /api/note-delete?id=            -> {}
    PUT  /api/delete?w=&path=&recursive= -> {deleted: path}                         (a file, a link, or with
                                            recursive=1 a folder and everything in it; never the worktree)
    GET  /api/commands?after=            -> {commands: [{seq, action, ...}], last}  (waits up to 25 s; notify: a plugin's
                                            notification {title, text}; action
                                            open/close a tab, problems of a file, a file's unsaved text checked,
                                            plugins' status changed)
    GET  /api/problems?w=&path=          -> {problems: [{plugin, line, column, end_line, end_column, message,
                                            severity}]}
    GET  /api/plugins                    -> {plugins: [{name, enabled, status, message, description}],
                                            log: [{at, plugin, message}]}  (every shipped plugin; status off when
                                            not enabled; description: its docstring)
    PUT  /api/plugins  {name, enabled}   -> the same                                (loads or drops it now and stores
                                            [plugins] enabled in settings.user.toml)
    GET  /api/appearance                 -> {values: {key: value}, choices: {key: [value]}, labels: {value: label}}
    PUT  /api/appearance  {key: value}   -> {values}                              (written to settings.user.toml)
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
    PUT  /api/term  {worktree}     -> {id}                                        (the worktree's terminal: the one running
                                            there, else a new shell in a PTY, cwd = the worktree)
    GET  /api/terms               -> {terms: [{id, pid, cwd, alive, cols, rows}]}  (every terminal, oldest first)
    GET  /api/term/info?id=       -> {id, pid, cwd, alive, cols, rows, env, os}   (one terminal's connection facts)
    PUT  /api/term/input  {id, data} (data: base64 keystrokes) -> {}
    GET  /api/term/output?id=&after= -> {chunk: base64, at, alive}              (long poll on the PTY's output)
    PUT  /api/term/resize  {id, cols, rows} -> {}                                (TIOCSWINSZ on the PTY)
    PUT  /api/term/kill  {id} -> {}                                              (end the shell; closing a tab only detaches)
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
    GET  /preview/markdown?w=&path=      -> an HTML page; a click on a worktree link posts {type: 'open', path}
                                            to the parent window
    GET  /api/doc?name=                  -> {name, title, path, html, docs: [{name, title, path}]}  (one of DOCS,
                                            the editor's own documents, as HTML for the page; raw HTML left out)
"""

import base64
import json
from dataclasses import dataclass
from pathlib import Path

from editor import appearance, diff, fileinfo, files, git, markdown_render, shortcuts, tree
from editor.languages import language_of
from editor.paths import resolve_in, worktree_dir
from editor.plugin_api import FileInfo
from editor.plugins import Plugins
from editor.session import Session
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
}


@dataclass(frozen=True)
class Context:
    settings: Settings
    worktrees: Worktrees
    session: Session | None = None
    mcp_token: str = ''  # what an MCP client must send as its bearer token
    plugins: Plugins | None = None
    terms: 'Terminals | None' = None  # the PTYs behind terminal tabs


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
    return {'worktrees': names}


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
    old = git.head_version(base, relative) or b''
    new = path.read_bytes() if path.is_file() else b''
    return {'rows': diff.side_by_side(old.decode('utf-8', errors='replace'), new.decode('utf-8', errors='replace'))}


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


def put_note(ctx: Context, params: dict, body: dict) -> dict:
    worktree_dir(ctx.worktrees, body['worktree'])
    note = {key: body[key] for key in ('worktree', 'path', 'from_line', 'to_line', 'quote', 'text')}
    on = body.get('on') if body.get('on') in ('diff', 'info') else 'file'
    note['on'] = 'worktree' if not note['path'] else on
    return {'id': ctx.session.add_note(note)}


def get_notes(ctx: Context, params: dict) -> dict:
    worktree_dir(ctx.worktrees, params['w'])
    return {'notes': [note for note in ctx.session.notes() if note['worktree'] == params['w']]}


def put_note_edit(ctx: Context, params: dict, body: dict) -> dict:
    text = body['text'].strip()
    if not text:
        raise ValueError('a note needs text')
    ctx.session.edit_note(int(params['id']), text)
    return {}


def put_note_delete(ctx: Context, params: dict) -> dict:
    ctx.session.clear_notes([int(params['id'])])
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
    """Turn one shipped plugin on or off, now and in settings.user.toml."""
    if not ctx.plugins:
        raise ValueError('plugins are not running')
    ctx.plugins.set_enabled(str(body['name']), bool(body['enabled']))
    settings_module.write_plugins_enabled(ctx.plugins.enabled())
    return get_plugins(ctx, params)


def get_appearance(ctx: Context, params: dict) -> dict:
    return {'values': appearance.read(), 'choices': appearance.CHOICES, 'labels': appearance.LABELS}


def put_appearance(ctx: Context, params: dict, body: dict) -> dict:
    return {'values': appearance.write(body)}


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
            'worktree_shortcuts': shortcuts.read_worktree_shortcuts()}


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


def put_term(ctx: Context, params: dict, body: dict) -> dict:
    base = worktree_dir(ctx.worktrees, body['worktree'])
    return {'id': ctx.terms.spawn(base)}


def put_term_input(ctx: Context, params: dict, body: dict) -> dict:
    ctx.terms.write(int(body['id']), base64.b64decode(body['data']))
    return {}


def get_term_output(ctx: Context, params: dict) -> dict:
    return ctx.terms.output_after(int(params['id']), int(params.get('after', 0)))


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
    if params['w'] not in ctx.worktrees.directories:
        found = fileinfo.git_section(base, relative)
        if found:
            general.append(found)
    info = _file_info(ctx, params['w'], base, path, text)
    general[0]['rows'].insert(1, ['Language', info.language or '—'])
    plugins = ctx.plugins.file_info(info) if ctx.plugins else []
    problems = ctx.plugins.problems(params['w'], relative) if ctx.plugins else []
    return {'general': general, 'plugins': plugins, 'problems': problems}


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
    return {'lines': git.blame(base, path.relative_to(base).as_posix())}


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


def get_markdown_preview(ctx: Context, params: dict) -> markdown_render.Page:
    base, path = _target(ctx, params)
    text = files.read_text(path, ctx.settings.max_text_bytes)['text']
    return markdown_render.render_page(text, path.relative_to(base).as_posix(), root=base, worktree=params['w'])
