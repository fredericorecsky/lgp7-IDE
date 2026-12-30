"""What a plugin sees: the whole contract between the editor and plugins/<name>.py. See docs/plugins.md.

A plugin is a module whose function names are its subscriptions; the editor calls only those it defines:

    LANGUAGES = {'python'}                    # optional: only files of these languages reach the plugin
    EXTENSIONS = {'png', 'jpg'}               # optional: or of these extensions (a file without a language)
    TIMEOUT_SEC = 60                          # optional: its calls' time limit, when the setting's is too short
    def check(api) -> str | None              # at start: why the plugin cannot run (None: it can)
    def before_save(file, text, api) -> Verdict | None   # hook: refuse the save, or replace the text
    def file_info(file, api) -> Section | list[Section] | None   # hook: what the plugin knows of the file
    def table(file, limit, api) -> dict | None            # hook: the file's first `limit` rows as a table for a
                                              # tab's data view: {columns: [{name, type}], rows: [[value]],
                                              # total: int, note: str}; GET /api/table asks for it
    def actions(file, api) -> list[tuple[str, str]]       # hook: (name, label) offered in the selection menu
    def run_action(name, file, text, lines, api) -> Verdict | None   # hook: the action on the unsaved text;
                                              # lines: (first, last) selected, 1-based; Verdict.text replaces it
    def on_<event>(event, api)                # an event, e.g. on_file_saved for 'file.saved' (EVENTS below)

Besides reporting problems and facts, a plugin can show the user a notification bar: api.notify(text).

Plugins get data and the PluginAPI below, nothing else: no HTTP, no page, no other plugin's state.
"""

import logging
import os
import subprocess
import threading
from dataclasses import dataclass, field
from pathlib import Path
from shutil import which

API_VERSION = 1
# Events, sent after the API call they name has succeeded; file.read: any client (UI, MCP) read a file as text;
# file.changed: the UI's unsaved text of a file, sent once typing has paused (data: text); git.staged: one file,
# or with file None and data {worktree, tracked: True} after staging every tracked change; git.status: any client
# read a worktree's git status (data: worktree, folder, branch); git.reverted, git.stashed: one file;
# path.deleted: a file, link or folder deleted (data: worktree, path, folder).
# A plugin handles one by defining on_<name, with _ for .>: on_file_saved, on_git_committed.
EVENTS = (
    'file.read', 'file.changed', 'file.saved', 'file.created', 'folder.created', 'path.deleted',
    'git.status', 'git.staged', 'git.reverted', 'git.stashed', 'git.committed', 'view.changed',
)
MAX_OUTPUT_BYTES = 1_000_000
# A notification's text is cut here: one line on the bar.
NOTIFY_CHARS = 160
# The plugins' folder and its uv-made environment (plugins/pyproject.toml, plugins/uv.lock -> plugins/.venv).
PLUGINS_DIR = Path(__file__).resolve().parent.parent / 'plugins'
_HELPER_ENV_SYNCING = False


@dataclass(frozen=True)
class FileInfo:
    worktree: str
    path: str  # inside the worktree, with /
    absolute: Path
    language: str | None
    open: bool  # a tab shows it in the UI


@dataclass(frozen=True)
class Event:
    name: str  # one of EVENTS
    file: FileInfo | None  # None for events about no file (git.committed, view.changed)
    data: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Problem:
    line: int  # 1-based
    message: str
    column: int = 1  # 1-based
    end_line: int | None = None  # None: to the end of `line`
    end_column: int | None = None
    severity: str = 'error'  # 'error' refuses a save; 'warning' is only shown


@dataclass(frozen=True)
class Verdict:
    """A before_save answer: errors refuse the save; text, when set, is saved instead of the user's (a formatter)."""

    problems: list[Problem] = field(default_factory=list)
    text: str | None = None


@dataclass(frozen=True)
class PullRequest:
    """The worktree branch's pull (or merge) request, whatever the forge."""

    number: int
    title: str
    state: str  # open, closed, merged
    url: str
    draft: bool = False
    base: str = ''  # the branch it merges into
    head: str = ''  # the branch it comes from
    review: str | None = None  # e.g. approved, changes requested, review required
    checks: str | None = None  # e.g. '5 passed, 1 failed, 2 pending'


@dataclass(frozen=True)
class Section:
    """A titled part of a file's information (the Info view): key/value rows, and or a block of text."""

    title: str
    rows: list[tuple[str, str]] = field(default_factory=list)
    text: str | None = None


@dataclass(frozen=True)
class RunResult:
    returncode: int
    stdout: str
    stderr: str


class PluginAPI:
    """One per plugin. `settings` is its [plugins.<name>] table."""

    def __init__(self, name: str, settings: dict, report, report_worktree=None, on_log=None, on_notify=None):
        self.name = name
        self.settings = settings
        self._report = report
        self._report_worktree = report_worktree
        self._on_log = on_log or (lambda name, message: None)
        self._on_notify = on_notify or (lambda name, text: None)
        self._logger = logging.getLogger(f'plugins.{name}')

    def read(self, file: FileInfo) -> str:
        return file.absolute.read_text(encoding='utf-8')

    def which(self, program: str) -> str | None:
        """The program's path: as given when it is a path that exists, else from PATH; None when not found."""
        path = Path(program).expanduser()
        if '/' in program:
            return str(path) if path.is_file() else None
        return which(program)

    def helper_python(self) -> str | None:
        """The Python the plugin's helper scripts run with: the `python` setting when set (unchanged behaviour for
        those who configured it), else plugins/.venv/bin/python when uv made it; None when neither is there."""
        configured = self.settings.get('python')
        if configured:
            return self.which(str(Path(configured).expanduser()))
        candidate = PLUGINS_DIR / '.venv' / 'bin' / 'python'
        return str(candidate) if candidate.is_file() else None

    def ensure_helper_env(self) -> bool:
        """Make sure plugins/.venv exists: when it is missing and uv is on PATH, run `uv sync --project plugins
        --locked` once, in the background (logged under this plugin's name). True when the helper Python is
        there now; False while the sync runs (the plugin reports "preparing its environment") or without uv."""
        if self.helper_python():
            return True
        global _HELPER_ENV_SYNCING
        if _HELPER_ENV_SYNCING or not which('uv'):
            return False
        _HELPER_ENV_SYNCING = True

        def sync():
            global _HELPER_ENV_SYNCING
            self.log('preparing the plugins environment: uv sync --project plugins --locked')
            try:
                result = subprocess.run(['uv', 'sync', '--project', str(PLUGINS_DIR), '--locked'],
                                        capture_output=True, text=True, timeout=300, check=False)
                if result.returncode == 0:
                    self.log('the plugins environment is ready')
                    self._on_notify(self.name, 'the plugins environment is ready (plugins/.venv)')
                else:
                    self.log(f'uv sync failed: {result.stderr.strip()[-200:]}')
            except (OSError, subprocess.TimeoutExpired) as error:
                self.log(f'uv sync failed: {error}')
            finally:
                _HELPER_ENV_SYNCING = False

        threading.Thread(target=sync, daemon=True).start()
        return False

    def run(
        self, argv: list[str], cwd: Path | None = None, input: str | None = None, timeout: float = 30,  # noqa: A002
        env: dict | None = None,
    ) -> RunResult:
        """Run a program: no shell, a timeout (TimeoutExpired is raised), output cut at MAX_OUTPUT_BYTES. env adds
        variables to the editor's environment."""
        environment = {**os.environ, **env} if env else None
        result = subprocess.run(argv, cwd=cwd, input=input, capture_output=True, text=True, timeout=timeout, check=False, env=environment)
        return RunResult(result.returncode, result.stdout[:MAX_OUTPUT_BYTES], result.stderr[:MAX_OUTPUT_BYTES])

    def report(self, file: FileInfo, problems: list[Problem]) -> None:
        """This plugin's problems for the file, replacing those it reported before ([] clears them)."""
        self._report(self.name, file, problems)

    def report_worktree(self, worktree: str, pull_request: PullRequest | None) -> None:
        """What this plugin knows of the worktree's branch, replacing what it reported before (None: no pull request)."""
        self._report_worktree(self.name, worktree, pull_request)

    def log(self, message: str) -> None:
        """A line in editor.log and in the plugins' log (Worktree → Plugins)."""
        self._logger.info(message)
        self._on_log(self.name, message)

    def notify(self, text: str) -> None:
        """A notification bar on the page, headed by the plugin's name, gone after a few seconds (not shown when the
        user turned notifications off). For what the user should see now; it is logged too. Cut at NOTIFY_CHARS."""
        text = ' '.join(str(text).split())[:NOTIFY_CHARS]
        self.log(f'notified: {text}')
        self._on_notify(self.name, text)
