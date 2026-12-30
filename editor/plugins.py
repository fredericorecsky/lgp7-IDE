"""The plugin loop: loads the enabled plugins from plugins_user/ and plugins/ (a name resolves in the user folder
first, so a user plugin can shadow a shipped one), runs their hooks inside API calls, and hands them events
from a queue on one worker thread. See docs/plugins.md.

A plugin that cannot load, or whose check() fails, is unavailable: never called. A call that raises or times out
marks the plugin failing and is skipped; its next successful call clears that. Neither stops the editor or a save.
Problems are kept per file and per plugin, and worktree facts (the pull request) per worktree and per plugin, in
memory; on_change and on_worktree_change tell the server when they or a status change. The log keeps the last
LOG_LINES lines since start: loads, checks, status changes, failures and the plugins' own api.log lines.
"""

import ast
import importlib.util
import logging
import queue
import time
from collections import deque
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as CallTimeout
from dataclasses import asdict
from pathlib import Path
from types import ModuleType

from editor.plugin_api import Event, FileInfo, PluginAPI, Problem, PullRequest, Section

PROJECT_DIR = Path(__file__).resolve().parent.parent
PLUGINS_DIR = PROJECT_DIR / 'plugins'
# The user's own plugins (git-ignored, like settings.user.toml): drop <name>.py here and list the name in
# [plugins] enabled, and it loads — resolved before plugins/, so it can shadow a shipped plugin of the same name.
USER_PLUGINS_DIR = PROJECT_DIR / 'plugins_user'
NAME = re.compile(r'[a-z_][a-z0-9_]*')


def shipped(folder: Path = PLUGINS_DIR) -> list[str]:
    """The plugins in the folder: one module each, by name."""
    return sorted(path.stem for path in folder.glob('*.py') if NAME.fullmatch(path.stem))


def describe(name: str, folder: Path = PLUGINS_DIR) -> str:
    """A plugin's docstring, read from its source without running it ('' when it has none or does not parse)."""
    path = folder / f'{name}.py'
    if not NAME.fullmatch(name) or not path.is_file():
        return ''
    try:
        return ast.get_docstring(ast.parse(path.read_text(encoding='utf-8'))) or ''
    except (SyntaxError, UnicodeDecodeError, ValueError):
        return ''


def find(name: str, folder: Path = PLUGINS_DIR, user_folder: Path = USER_PLUGINS_DIR) -> Path | None:
    """A plugin's file by name: the user folder first (a user plugin shadows a shipped one), then `folder`;
    None when neither has it or the name is not a plain lower-case identifier."""
    if not NAME.fullmatch(name):
        return None
    for directory in (user_folder, folder):
        path = directory / f'{name}.py'
        if path.is_file():
            return path
    return None
LOG_LINES = 500
logger = logging.getLogger(__name__)


class _Plugin:
    def __init__(self, name: str, api: PluginAPI):
        self.name = name
        self.api = api
        self.module: ModuleType | None = None
        self.status = 'ok'  # ok, unavailable (never called), failing (its last call raised or timed out)
        self.message = ''

    def wants(self, file: FileInfo | None) -> bool:
        """Whether the file reaches the plugin: every file without LANGUAGES or EXTENSIONS, else one matching either."""
        languages = getattr(self.module, 'LANGUAGES', None)
        extensions = getattr(self.module, 'EXTENSIONS', None)
        if file is None or (languages is None and extensions is None):
            return True
        extension = file.path.rsplit('.', 1)[-1].lower() if '.' in file.path.rsplit('/', 1)[-1] else ''
        return file.language in (languages or ()) or extension in (extensions or ())


class Plugins:
    def __init__(
        self, names, settings_by_name: dict, timeout_sec: float, on_change, folder: Path = PLUGINS_DIR,
        user_folder: Path = USER_PLUGINS_DIR, on_handled=None, on_worktree_change=None, on_notify=None,
    ):
        """on_change(file) runs when a file's problems change, on_change(None) when a plugin's status does;
        on_handled(event) once every plugin has handled an event; on_worktree_change(worktree) when a worktree's
        facts do; on_notify(plugin, text) when a plugin asks for a notification."""
        self._on_handled = on_handled or (lambda event: None)
        self._on_worktree_change = on_worktree_change or (lambda worktree: None)
        self._worktrees: dict[str, dict[str, PullRequest | None]] = {}
        self._log: deque[dict] = deque(maxlen=LOG_LINES)
        self._lock = threading.Lock()
        self._problems: dict[tuple[str, str], dict[str, list[Problem]]] = {}
        self._on_change = on_change
        self._timeout = timeout_sec
        self._pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix='plugin-call')
        self._queue: queue.Queue[Event] = queue.Queue()
        self._plugins: list[_Plugin] = []
        self._folder = folder
        self._user_folder = user_folder
        self._settings_by_name = settings_by_name
        self._on_notify = on_notify or (lambda plugin, text: None)
        for name in names:
            self._add(name)
        threading.Thread(target=self._loop, name='plugin-loop', daemon=True).start()

    def _add(self, name: str) -> None:
        plugin = _Plugin(name, PluginAPI(name, self._settings_by_name.get(name, {}), self._store, self._store_worktree, self._note, self._on_notify))
        self._plugins.append(plugin)
        self._load(plugin)

    def _load(self, plugin: _Plugin) -> None:
        path = find(plugin.name, self._folder, self._user_folder)
        if path is None:
            self._set_status(plugin, 'unavailable', f'no plugin file {self._user_folder.name}/{plugin.name}.py or {self._folder.name}/{plugin.name}.py')
            return
        try:
            spec = importlib.util.spec_from_file_location(f'editor_plugins.{plugin.name}', path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
        except Exception as error:  # noqa: BLE001 - any error in a plugin's import only disables that plugin
            logger.exception('plugin %s did not load', plugin.name)
            self._set_status(plugin, 'unavailable', f'did not load: {error!r}')
            return
        plugin.module = module
        where = path.relative_to(PROJECT_DIR) if PROJECT_DIR in path.parents else path
        self._note(plugin.name, f'loaded from {where}')
        check = getattr(module, 'check', None)
        if check:
            reason = self._call(plugin, check)
            if plugin.status == 'failing' or reason:
                self._set_status(plugin, 'unavailable', reason or plugin.message)

    # Called from the API

    def before_save(self, file: FileInfo, text: str) -> tuple[str, list[dict]]:
        """Every before_save hook in order: the text to save (a formatter may change it) and all problems found.
        A save is refused when any problem is an error; formatting stops at the first refusal."""
        found = []
        for plugin in self._active(file):
            hook = getattr(plugin.module, 'before_save', None)
            if not hook:
                continue
            verdict = self._call(plugin, hook, file, text)
            problems = list(verdict.problems) if verdict else []
            self._store(plugin.name, file, problems)
            found += [_as_dict(plugin.name, problem) for problem in problems]
            refused = any(problem['severity'] == 'error' for problem in found)
            if verdict and verdict.text is not None and not refused:
                text = verdict.text
        return text, found

    def file_info(self, file: FileInfo) -> list[dict]:
        """Every file_info hook in order: [{plugin, title, rows, text}]. A failing hook adds nothing."""
        found = []
        for plugin in self._active(file):
            hook = getattr(plugin.module, 'file_info', None)
            if not hook:
                continue
            answer = self._call(plugin, hook, file)
            sections = [answer] if isinstance(answer, Section) else list(answer or [])
            found += [{'plugin': plugin.name, 'title': s.title, 'rows': [list(row) for row in s.rows], 'text': s.text} for s in sections]
        return found

    def offers_table(self, file: FileInfo) -> bool:
        """Whether an active plugin can table this file (GET /api/file says so, so a tab can cycle to a data view)."""
        return any(getattr(plugin.module, 'table', None) for plugin in self._active(file))

    def table(self, file: FileInfo, limit: int) -> dict:
        """The first active plugin with a table hook answers: {columns: [{name, type}], rows, total, note}."""
        for plugin in self._active(file):
            hook = getattr(plugin.module, 'table', None)
            if hook:
                answer = self._call(plugin, hook, file, limit)
                if answer:
                    return answer
        raise KeyError(f'no plugin tables {file.path}')

    def actions(self, file: FileInfo) -> list[dict]:
        """The actions plugins offer for the file's selection menu: [{plugin, name, label}]."""
        found = []
        for plugin in self._active(file):
            hook = getattr(plugin.module, 'actions', None)
            if hook and getattr(plugin.module, 'run_action', None):
                found += [{'plugin': plugin.name, 'name': name, 'label': label} for name, label in self._call(plugin, hook, file) or []]
        return found

    def run_action(self, plugin_name: str, name: str, file: FileInfo, text: str, lines: tuple[int, int] | None) -> str | None:
        """One plugin's action on the text: the new text, or None when it changes nothing (or failed)."""
        plugin = next((p for p in self._active(file) if p.name == plugin_name and getattr(p.module, 'run_action', None)), None)
        if plugin is None:
            raise KeyError(f'no action {plugin_name}.{name} for this file')
        verdict = self._call(plugin, plugin.module.run_action, name, file, text, lines)
        return verdict.text if verdict and verdict.text is not None and verdict.text != text else None

    def emit(self, name: str, file: FileInfo | None = None, **data) -> None:
        """Queue an event for the loop; returns at once."""
        self._queue.put(Event(name, file, data))

    def problems(self, worktree: str, path: str) -> list[dict]:
        with self._lock:
            by_plugin = self._problems.get((worktree, path), {})
            return [_as_dict(name, problem) for name, problems in by_plugin.items() for problem in problems]

    def all_problems(self) -> list[dict]:
        """Every file with problems: [{worktree, path, problems}]."""
        with self._lock:
            keys = sorted(self._problems)
        return [{'worktree': worktree, 'path': path, 'problems': self.problems(worktree, path)} for worktree, path in keys]

    def pull_request(self, worktree: str) -> dict | None:
        """The first pull request a plugin reported for the worktree, with that plugin's name; None without one."""
        with self._lock:
            reported = self._worktrees.get(worktree, {})
            for plugin in self._plugins:
                found = reported.get(plugin.name)
                if found:
                    return {'source': plugin.name, **asdict(found)}
        return None

    def log(self) -> list[dict]:
        """The plugins' log since start, oldest first: [{at, plugin, message}]."""
        with self._lock:
            return list(self._log)

    def statuses(self) -> list[dict]:
        return [{'name': plugin.name, 'status': plugin.status, 'message': plugin.message} for plugin in self._plugins]

    def enabled(self) -> list[str]:
        return [plugin.name for plugin in self._plugins]

    def catalogue(self) -> list[dict]:
        """Every plugin in plugins_user/ and plugins/, enabled or not, and any enabled one without a file:
        {name, enabled, status, message, description, user}. Disabled plugins are described from their docstring,
        never imported."""
        loaded = {plugin.name: plugin for plugin in self._plugins}
        names = sorted(set(shipped(self._user_folder)) | set(shipped(self._folder)) | set(loaded))
        return [{
            'name': name,
            'enabled': name in loaded,
            'status': loaded[name].status if name in loaded else 'off',
            'message': loaded[name].message if name in loaded else '',
            'description': describe(name, self._user_folder) or describe(name, self._folder),
            'user': (self._user_folder / f'{name}.py').is_file(),
        } for name in names]

    def set_enabled(self, name: str, on: bool) -> None:
        """Load a plugin (shipped or the user's own) now, or drop one: its problems and worktree facts go with it."""
        if find(name, self._folder, self._user_folder) is None:
            raise ValueError(f'no plugin named {name}')
        present = name in self.enabled()
        if on and not present:
            self._add(name)
            self._note(name, 'enabled')
        elif not on and present:
            self._plugins = [plugin for plugin in self._plugins if plugin.name != name]
            with self._lock:
                for by_plugin in self._problems.values():
                    by_plugin.pop(name, None)
                for by_plugin in self._worktrees.values():
                    by_plugin.pop(name, None)
            self._note(name, 'disabled')
        self._on_change(None)

    def wait_idle(self) -> None:
        """Until every queued event is handled (tests)."""
        self._queue.join()

    # Inside

    def _active(self, file: FileInfo | None) -> list[_Plugin]:
        return [plugin for plugin in self._plugins if plugin.status != 'unavailable' and plugin.wants(file)]

    def _loop(self) -> None:
        while True:
            event = self._queue.get()
            handler_name = 'on_' + event.name.replace('.', '_')
            for plugin in self._active(event.file):
                handler = getattr(plugin.module, handler_name, None)
                if handler:
                    self._call(plugin, handler, event)
            self._on_handled(event)
            self._queue.task_done()

    def _call(self, plugin: _Plugin, function, *args):
        """function(*args, api) with the timeout (the plugin's TIMEOUT_SEC when it sets one); None when it raised or
        timed out (the plugin is then failing)."""
        timeout = getattr(plugin.module, 'TIMEOUT_SEC', self._timeout)
        future = self._pool.submit(function, *args, plugin.api)
        try:
            result = future.result(timeout=timeout)
        except CallTimeout:
            self._set_status(plugin, 'failing', f'{function.__name__} took over {timeout:g} s')
            return None
        except Exception as error:  # noqa: BLE001 - a plugin's error is its status, never the editor's
            logger.warning('plugin %s: %s raised %r', plugin.name, function.__name__, error)
            self._set_status(plugin, 'failing', f'{function.__name__} raised {error!r}')
            return None
        if plugin.status == 'failing':
            self._set_status(plugin, 'ok', '')
        return result

    def _set_status(self, plugin: _Plugin, status: str, message: str) -> None:
        if (plugin.status, plugin.message) == (status, message):
            return
        plugin.status, plugin.message = status, message
        self._note(plugin.name, f'{status}: {message}' if message else status)
        self._on_change(None)

    def _note(self, name: str, message: str) -> None:
        with self._lock:
            self._log.append({'at': time.strftime('%H:%M:%S'), 'plugin': name, 'message': message})

    def _store(self, name: str, file: FileInfo, problems: list[Problem]) -> None:
        """A plugin's problems for a file, replacing its earlier ones."""
        key = (file.worktree, file.path)
        with self._lock:
            by_plugin = self._problems.setdefault(key, {})
            if by_plugin.get(name, []) == list(problems):
                return
            if problems:
                by_plugin[name] = list(problems)
            else:
                by_plugin.pop(name, None)
            if not by_plugin:
                del self._problems[key]
        self._on_change(file)


    def _store_worktree(self, name: str, worktree: str, pull_request: PullRequest | None) -> None:
        with self._lock:
            reported = self._worktrees.setdefault(worktree, {})
            if name in reported and reported[name] == pull_request:
                return
            reported[name] = pull_request
        self._on_worktree_change(worktree)


def _as_dict(plugin: str, problem: Problem) -> dict:
    return {'plugin': plugin, **asdict(problem)}
