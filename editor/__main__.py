"""Run the editor: `python -m editor` (or `./lgp7` with no command) runs the server in the foreground; with a
command it runs the lifecycle: start | stop | status | open | toggle | restart | logs | check (editor/control.py).

`./lgp7` wraps this in `uv run --locked`, so the environment comes from uv.lock and the background server started
by `start` runs on that environment's Python alone.
"""

import argparse
import logging
import sys


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog='lgp7', description='LGP7 IDE: no command runs the server in the foreground; a command runs its lifecycle.')
    parser.add_argument('command', nargs='?', choices=('start', 'stop', 'status', 'open', 'toggle', 'restart', 'logs', 'check'),
                        help='start/stop/status/open/toggle/restart/logs/check: the lifecycle (editor/control.py); none: the server, foreground')
    parser.add_argument('--no-open', action='store_true', help='start/restart: do not open the window')
    parser.add_argument('-f', '--follow', action='store_true', help='logs: follow the log')
    args = parser.parse_args(argv)
    if args.command is None:
        logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
        from editor.server import serve
        from editor.settings import load_settings
        serve(load_settings())
        return 0
    from editor import control
    return control.run(args)


if __name__ == '__main__':
    sys.exit(main())
