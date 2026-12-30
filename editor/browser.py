"""Open the editor in the browser once it answers on its port: `./lgp7 start`/`open` call open_editor() in-process.

python -m editor.browser [--no-open]: waits up to WAIT_SEC for 127.0.0.1:<port>, prints the URL, opens it
unless --no-open; exits 1 when the server never answers.

With Chromium or Chrome installed, the editor opens as one window of its own (`--app`), with a dedicated browser
profile (`--user-data-dir` under the OS's data home): no cookies, storage or extensions shared with the main
browser, and nothing of the profile in the repo. Without one, it opens as a tab in the default browser.
"""

import os
import shutil
import socket
import subprocess
import sys
import time
import webbrowser
from pathlib import Path

from editor import appearance
from editor.settings import HOST, load_settings

WAIT_SEC = 10

CHROMIUMS = ('chromium', 'chromium-browser', 'google-chrome', 'google-chrome-stable', 'chrome')
MAC_APPS = ('Chromium', 'Google Chrome')


def profile_dir() -> Path:
    """The dedicated browser profile for the app window: under the OS's data home, never in the repo."""
    if sys.platform == 'darwin':
        return Path.home() / 'Library' / 'Application Support' / 'lgp7-ide'
    base = os.environ.get('XDG_DATA_HOME') or str(Path.home() / '.local' / 'share')
    return Path(base) / 'lgp7-ide'


def app_command(url: str, scale: float = 1) -> list[str] | None:
    """How to open the URL as one window of its own with the dedicated profile, or None without Chromium/Chrome.
    On Linux (X11 without fractional scaling renders small) scale != 1 is passed as the window's device scale
    factor; macOS scales natively, so there it is ignored."""
    profile = f'--user-data-dir={profile_dir()}'
    if sys.platform == 'darwin':
        for app in MAC_APPS:
            if (Path('/Applications') / f'{app}.app').exists():
                return ['open', '-na', app, '--args', f'--app={url}', profile]
        return None
    for name in CHROMIUMS:
        binary = shutil.which(name)
        if binary:
            command = [binary, f'--app={url}', profile]
            if scale and scale != 1:
                command.append(f'--force-device-scale-factor={scale}')
            return command
    return None


def wait_for_port(port: int, timeout: int = WAIT_SEC) -> bool:
    """True when something answers on 127.0.0.1:port within `timeout` seconds."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            socket.create_connection((HOST, port), timeout=0.5).close()
            return True
        except OSError:
            time.sleep(0.2)
    return False


def open_editor(port: int, no_open: bool = False, timeout: int = WAIT_SEC) -> bool:
    """Wait for the editor on its port, say the URL, open the window unless `no_open`. False when it never answers.
    Called in-process by the lifecycle commands (editor/control.py), not as a second process."""
    url = f'http://{HOST}:{port}'
    if not wait_for_port(port, timeout):
        print(f'The editor did not answer on {url} within {timeout} s: see editor.log', file=sys.stderr)
        return False
    print(f'Editor on {url}')
    if no_open:
        return True
    command = app_command(url, appearance.read().get('window_scale', 1))
    if command:
        print(f'As one window, with its own profile ({profile_dir()}): {command[0]} --app …')
        subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        webbrowser.open(url)
    return True


def main(argv=None) -> int:
    args = sys.argv[1:] if argv is None else argv
    return 0 if open_editor(load_settings().port, no_open='--no-open' in args) else 1


if __name__ == '__main__':
    sys.exit(main())
