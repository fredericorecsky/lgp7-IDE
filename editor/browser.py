"""Open the editor in the browser once it answers on its port: `make run` uses it after starting the server.

python -m editor.browser [--no-open]: waits up to WAIT_SEC for 127.0.0.1:<port>, prints the URL, opens it in the
default browser unless --no-open; exits 1 when the server never answers.
"""

import socket
import sys
import time
import webbrowser

from editor.settings import HOST, load_settings

WAIT_SEC = 10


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
    if '--no-open' not in sys.argv:
        webbrowser.open(url)
    return 0


if __name__ == '__main__':
    sys.exit(main())
