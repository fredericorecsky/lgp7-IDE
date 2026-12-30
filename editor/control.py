"""The editor's lifecycle commands behind `./lgp7` / `python -m editor …`: start, stop, status, open, toggle,
restart, logs, check.

The pid file (.editor.pid, in the editor's folder) is JSON — {"pid", "port", "commit", "dirty", "lock", "started"}:
what the running server was started from. A plain number (the old make-based lifecycle) is still read. A pid whose
process is gone, or whose command line is not this editor, is stale: the file is removed and the command carries
on. `start` launches `sys.executable -m editor` detached (start_new_session=True), so the server is a session
leader and its terminal PTYs are its own process group; `stop` signals the group. When the commit or the uv.lock
hash on disk differs from the running one, status/toggle say so and suggest ./lgp7 restart; toggle on a
changed-code editor restarts instead of stopping. A failure with no terminal to print on (a launcher, a key
binding) also shows a desktop notification when the OS has one.
"""

import hashlib
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from editor import browser
from editor.settings import load_settings

EDITOR_DIR = Path(__file__).resolve().parent.parent
PID_FILE = EDITOR_DIR / '.editor.pid'
LOG_FILE = EDITOR_DIR / 'editor.log'
WAIT_SEC = 10


def _log(action: str, detail: str = '') -> None:
    """One line per lifecycle action in editor.log, so a start that did nothing can be traced."""
    stamp = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    with LOG_FILE.open('a', encoding='utf-8') as stream:
        stream.write(f'{stamp} control: {action}' + (f' {detail}' if detail else '') + '\n')


def _notify_failure(message: str) -> None:
    """A desktop notification for a failure nobody will see on a terminal (a launcher, a key binding)."""
    if sys.stdout.isatty():
        return
    if sys.platform == 'darwin' and shutil.which('osascript'):
        subprocess.run(['osascript', '-e', f'display notification "{message}" with title "LGP7 IDE"'], capture_output=True, check=False)
    elif shutil.which('notify-send'):
        subprocess.run(['notify-send', 'LGP7 IDE', message], capture_output=True, check=False)


def _disk_state() -> dict:
    """What is on disk now: the checkout's commit ('' when not a git checkout), whether its tree has changes, and
    the hash of uv.lock."""
    def git(*args: str) -> str:
        try:
            return subprocess.run(['git', '-C', str(EDITOR_DIR), *args], capture_output=True, text=True, timeout=10, check=False).stdout.strip()
        except (OSError, subprocess.TimeoutExpired):
            return ''
    lock = EDITOR_DIR / 'uv.lock'
    return {
        'commit': git('rev-parse', 'HEAD'),
        'dirty': bool(git('status', '--porcelain')),
        'lock': f'sha256:{hashlib.sha256(lock.read_bytes()).hexdigest()}' if lock.exists() else '',
    }


def _read_pid() -> dict | None:
    """The pid file as a dict; a legacy plain-number file becomes {"pid": n}. None when absent or unreadable."""
    if not PID_FILE.exists():
        return None
    raw = PID_FILE.read_text(encoding='utf-8').strip()
    try:
        data = json.loads(raw)
    except ValueError:
        try:
            return {'pid': int(raw)}
        except ValueError:
            return None
    if isinstance(data, dict) and isinstance(data.get('pid'), int):
        return data
    if isinstance(data, int):
        return {'pid': data}
    return None


def _is_editor_process(pid: int) -> bool:
    """The pid lives and its command line is this editor (not an unrelated process that reused the pid)."""
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    try:
        command = subprocess.run(['ps', '-o', 'command=', '-p', str(pid)], capture_output=True, text=True, timeout=5, check=False).stdout
    except (OSError, subprocess.TimeoutExpired):
        return True  # no ps: the alive check is all we have
    return '-m editor' in command


def _running() -> dict | None:
    """The running editor's pid record, or None when not running (a stale pid file is removed and logged)."""
    info = _read_pid()
    if info is None:
        return None
    if not _is_editor_process(info['pid']):
        PID_FILE.unlink(missing_ok=True)
        _log('stale-pid', f"pid {info['pid']} was not this editor; pid file removed")
        return None
    return info


def _port_taken(port: int) -> bool:
    with socket.socket() as probe:
        return probe.connect_ex(('127.0.0.1', port)) == 0


def _mismatch(info: dict) -> str | None:
    """When the code on disk differs from what the running server was started from: 'running X, code on disk is
    Y: ./lgp7 restart' (the lock hash counts as code too)."""
    disk = _disk_state()
    if info.get('commit') and disk['commit'] and info['commit'] != disk['commit']:
        return f'running {info["commit"][:7]}, code on disk is {disk["commit"][:7]}: ./lgp7 restart'
    if info.get('lock') and disk['lock'] and info['lock'] != disk['lock']:
        return 'running an older uv.lock, the lock on disk changed: ./lgp7 restart'
    return None


def _write_pid(pid: int, port: int) -> None:
    state = _disk_state()
    record = {'pid': pid, 'port': port, 'commit': state['commit'], 'dirty': state['dirty'], 'lock': state['lock'],
              'started': datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}
    tmp = PID_FILE.with_suffix('.pid.tmp')
    tmp.write_text(json.dumps(record), encoding='utf-8')
    os.replace(tmp, PID_FILE)


def _fail(message: str) -> int:
    print(message, file=sys.stderr)
    _notify_failure(message)
    _log('failed', message)
    return 1


def _no_open(no_open: bool) -> bool:
    # LGP7_NO_OPEN=1: never open a window (headless machines, tests).
    return no_open or os.environ.get('LGP7_NO_OPEN') == '1'


def start(no_open: bool = False) -> int:
    """Start the server in the background when not running, wait for the port, open the window unless no_open."""
    no_open = _no_open(no_open)
    from editor import vendor
    bad = vendor.check()
    if bad:
        return _fail(f'vendored files do not match SHA256SUMS: {", ".join(bad[:3])} — run: python -m editor.vendor')
    running = _running()
    port = load_settings().port
    if running:
        print(f'Already running (pid {running["pid"]}, http://127.0.0.1:{running.get("port", port)})')
        mismatch = _mismatch(running)
        if mismatch:
            print(mismatch)
        if not no_open:
            browser.open_editor(running.get('port', port), no_open=False)
        return 0
    if _port_taken(port):
        return _fail(f'port {port} is held by another program: set another port in settings.toml')
    with LOG_FILE.open('a', encoding='utf-8') as log:
        process = subprocess.Popen([sys.executable, '-m', 'editor'], cwd=EDITOR_DIR, stdin=subprocess.DEVNULL,
                                   stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
    _write_pid(process.pid, port)
    _log('start', f'(pid {process.pid})')
    if not browser.wait_for_port(port, WAIT_SEC):
        if process.poll() is not None:
            PID_FILE.unlink(missing_ok=True)
            tail = LOG_FILE.read_text(encoding='utf-8', errors='replace').splitlines()[-5:]
            return _fail('The editor stopped on start; last log lines:\n  ' + '\n  '.join(tail))
        return _fail(f'The editor did not answer on port {port} within {WAIT_SEC} s')
    print(f'Started (pid {process.pid}, http://127.0.0.1:{port})')
    if not no_open:
        browser.open_editor(port, no_open=False)
    return 0


def stop() -> int:
    """Stop the server and its terminals (the process group); 'Not running' and exit 0 when it is not up."""
    running = _running()
    if running is None:
        print('Not running')
        return 0
    pid = running['pid']
    try:
        os.killpg(os.getpgid(pid), signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        pass
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and _is_editor_process(pid):
        time.sleep(0.1)
    if _is_editor_process(pid):
        try:
            os.killpg(os.getpgid(pid), signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
    PID_FILE.unlink(missing_ok=True)
    _log('stop', f'(pid {pid})')
    print('Stopped')
    return 0


def status() -> int:
    """'Running (pid N, http://…)' with a restart hint when the code on disk changed; exit 3 when not running."""
    running = _running()
    if running is None:
        print('Not running')
        return 3
    port = running.get('port', load_settings().port)
    print(f'Running (pid {running["pid"]}, http://127.0.0.1:{port})')
    mismatch = _mismatch(running)
    if mismatch:
        print(mismatch)
    return 0


def open_command() -> int:
    """Open the window, starting the server first when not running."""
    running = _running()
    if running is None:
        return start(no_open=False)  # honors LGP7_NO_OPEN
    print(f'Already running (pid {running["pid"]})')
    mismatch = _mismatch(running)
    if mismatch:
        print(mismatch)
    browser.open_editor(running.get('port', load_settings().port), no_open=False)
    return 0


def restart(no_open: bool = False) -> int:
    """Stop, then start (opening the window unless no_open)."""
    running = _running()
    if running is not None:
        stop()
    return start(no_open=no_open)


def toggle() -> int:
    """One command to bind to a key or launcher: stop when running — restart instead when the code on disk
    changed — else start and open."""
    running = _running()
    if running is None:
        return start(no_open=False)  # honors LGP7_NO_OPEN
    mismatch = _mismatch(running)
    if mismatch:
        print(mismatch)
        stop()
        code = start(no_open=False)  # honors LGP7_NO_OPEN
        if code == 0:
            disk = _disk_state()
            print(f'restarted on {disk["commit"][:7]}')
        return code
    return stop()


def logs(follow: bool = False) -> int:
    """The last lines of editor.log; -f follows (tail -f)."""
    if not LOG_FILE.exists():
        print('No editor.log yet')
        return 0
    if follow:
        return subprocess.run(['tail', '-f', str(LOG_FILE)]).returncode
    lines = LOG_FILE.read_text(encoding='utf-8', errors='replace').splitlines()
    print('\n'.join(lines[-200:]))
    return 0


def check() -> int:
    """What this machine needs, reported: python -m editor.requirements_check."""
    from editor import requirements_check
    return requirements_check.main([])


def run(args) -> int:
    if args.command == 'start':
        return start(no_open=args.no_open)
    if args.command == 'stop':
        return stop()
    if args.command == 'status':
        return status()
    if args.command == 'open':
        return open_command()
    if args.command == 'toggle':
        return toggle()
    if args.command == 'restart':
        return restart(no_open=args.no_open)
    if args.command == 'logs':
        return logs(follow=args.follow)
    if args.command == 'check':
        return check()
    raise ValueError(f'unknown command {args.command}')
