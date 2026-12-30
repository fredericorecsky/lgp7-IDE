"""The tarball for sharing: `python -m editor.dist` makes lgp7-ide-<version>.tar.gz — a folder with no local or
secret files inside (the same list as .gitignore, checked after tarring: a hit is a LEAK and fails the build).
Maintainer task; no user needs it.
"""

import re
import sys
import tarfile
from fnmatch import fnmatch
from pathlib import Path

from editor import __version__

PROJECT = Path(__file__).resolve().parent.parent
DIST_DIR = f'lgp7-ide-{__version__}'
DIST_TAR = PROJECT / f'{DIST_DIR}.tar.gz'
# Never in the tarball: git's data and every git-ignored runtime or local file (keep in step with .gitignore).
EXCLUDES = ('.git', '.venv', '.venv-plugins', 'plugins/.venv', '__pycache__', '*.pyc', '.mcp-token', '.editor.pid',
            'editor.log', 'settings.user.toml', 'lgp7-ide.db', 'note.txt', '.dist-staging', DIST_TAR.name, '*.icns',
            'plugins_user')
LEAK_PATTERN = re.compile(r'\.git/|\.venv|__pycache__|\.pyc$|\.mcp-token|\.editor\.pid|editor\.log|settings\.user\.toml|local\.mk')


def main() -> int:
    if DIST_TAR.exists():
        DIST_TAR.unlink()
    excluded = lambda path: any(part == pattern or fnmatch(path.name, pattern) for part in path.parts for pattern in EXCLUDES)
    with tarfile.open(DIST_TAR, 'w:gz') as tar:
        for path in sorted(PROJECT.rglob('*')):
            rel = path.relative_to(PROJECT)
            # files only: adding a directory would recurse into excluded children with it
            if path.is_dir() or excluded(rel):
                continue
            tar.add(path, arcname=f'{DIST_DIR}/{rel.as_posix()}')
    names = tarfile.open(DIST_TAR).getnames()
    leaks = [name for name in names if LEAK_PATTERN.search(name)]
    size = DIST_TAR.stat().st_size
    print(f'Made {DIST_TAR.name}: {len(names)} files, {size / 1e6:.1f} MB')
    if leaks:
        print(f'LEAK: local or secret files inside: {", ".join(leaks[:5])}', file=sys.stderr)
        DIST_TAR.unlink()
        return 1
    print('Checked: no local or secret files inside')
    return 0


if __name__ == '__main__':
    sys.exit(main())
