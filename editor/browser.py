"""Open the editor in the browser once it answers on its port: `make run` uses it after starting the server.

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


def app_command(url: str) -> list[str] | None:
    """How to open the URL as one window of its own with the dedicated profile, or None without Chromium/Chrome."""
    profile = f'--user-data-dir={profile_dir()}'
    if sys.platform == 'darwin':
        for app in MAC_APPS:
            if (Path('/Applications') / f'{app}.app').exists():
                return ['open', '-na', app, '--args', f'--app={url}', profile]
        return None
    for name in CHROMIUMS:
        binary = shutil.which(name)
        if binary:
            return [binary, f'--app={url}', profile]
    return None


def main() -> int:
    url = f'http://{HOST}:{load_settings().port}'
    deadline = time.monotonic() + WAIT_SEC
    while time.monotonic() < deadline:
        try:
            socket.create_connection((HOST, load_settings().port), timeout=0.5).close()
            break
        except OSError:
            time.sleep(0.2)
    else:
        print(f'The editor did not answer on {url} within {WAIT_SEC} s: see editor.log', file=sys.stderr)
        return 1
    print(f'Editor on {url}')
    if '--no-open' in sys.argv:
        return 0
    command = app_command(url)
    if command:
        print(f'As one window, with its own profile ({profile_dir()}): {command[0]} --app …')
        subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        webbrowser.open(url)
    return 0


if __name__ == '__main__':
    sys.exit(main())
