"""What the Info view shows of any file, before the plugins: the file system's facts, text statistics, and git's.

Sections are {title, rows: [[key, value]], text}, the shape plugins answer too. Git shows who changed the file
(authors), to follow up with them.
"""

import stat
import subprocess
import time
from pathlib import Path

from editor import git

FILE_TIMEOUT_SEC = 5
STATUS_WORDS = {'M': 'modified', 'A': 'added', 'D': 'deleted', 'R': 'renamed', 'C': 'copied', 'U': 'conflicted', 'T': 'type changed'}


def _when(seconds: float) -> str:
    return time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(seconds))


def _size(size: int) -> str:
    if size < 1024:
        return f'{size} bytes'
    scaled = float(size)
    for unit in ('KiB', 'MiB', 'GiB', 'TiB'):
        scaled /= 1024
        if scaled < 1024 or unit == 'TiB':
            return f'{scaled:.1f} {unit} ({size:,} bytes)'
    return ''


def _file_type(path: Path) -> str | None:
    """`file --brief`'s description, when the program is there."""
    try:
        result = subprocess.run(['file', '--brief', '--', str(path)], capture_output=True, text=True, timeout=FILE_TIMEOUT_SEC, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout.strip() or None


def file_section(base: Path, path: Path) -> dict:
    """path as named (not resolved): a link is described as a link, with its target."""
    info = path.lstat()
    rows = [
        ['Path', path.relative_to(base).as_posix()],
        ['Size', _size(info.st_size)],
        ['Type', _file_type(path) or '—'],
        ['Permissions', f'{stat.filemode(info.st_mode)} ({stat.S_IMODE(info.st_mode):04o})'],
        ['Modified', _when(info.st_mtime)],
        ['Changed (metadata)', _when(info.st_ctime)],
        ['Accessed', _when(info.st_atime)],
    ]
    if getattr(info, 'st_birthtime', None):
        rows.append(['Created', _when(info.st_birthtime)])
    if path.is_symlink():
        rows.append(['Link to', str(path.readlink())])
    if info.st_nlink > 1:
        rows.append(['Hard links', str(info.st_nlink)])
    return {'title': 'File', 'rows': rows, 'text': None}


def text_section(text: str, newline: str) -> dict:
    lines = text.split('\n')
    if lines and lines[-1] == '':
        lines.pop()
    indented = [line for line in lines if line[:1] in (' ', '\t')]
    tabs = sum(line.startswith('\t') for line in indented)
    indentation = 'none' if not indented else 'tabs' if tabs == len(indented) else 'spaces' if not tabs else 'tabs and spaces'
    rows = [
        ['Lines', f'{len(lines):,}'],
        ['Words', f'{len(text.split()):,}'],
        ['Characters', f'{len(text):,}'],
        ['Longest line', f'{max((len(line) for line in lines), default=0):,} characters'],
        ['Newline', {'\n': 'LF', '\r\n': 'CRLF', '\r': 'CR'}.get(newline, repr(newline))],
        ['Ends with a newline', 'yes' if text.endswith(('\n', '\r')) else 'no'],
        ['Indentation', indentation],
        ['Encoding', 'UTF-8'],
    ]
    return {'title': 'Text', 'rows': rows, 'text': None}


def binary_section(path: Path) -> dict:
    with path.open('rb') as stream:
        head = stream.read(16)
    return {'title': 'Content', 'rows': [['First bytes', head.hex(' ')]], 'text': None}


def git_section(repo: Path, relative: str, facts: dict | None = None) -> dict | None:
    if facts is None:
        facts = git.file_facts(repo, relative)
    if facts is None:
        return None
    code = facts['status']
    if code is None:
        status = 'unchanged' if facts['tracked'] else 'ignored' if facts['ignored'] else 'not tracked'
    elif code == '??':
        status = 'untracked'
    else:
        staged, unstaged = STATUS_WORDS.get(code[0]), STATUS_WORDS.get(code[1])
        status = ', '.join(filter(None, [staged and f'{staged} (staged)', unstaged and f'{unstaged} (not staged)']))
    rows = [['Status', status], ['Tracked', 'yes' if facts['tracked'] else 'no']]
    if facts['last']:
        last = facts['last']
        rows.append(['Last commit', f"{last['hash']} {last['date']} {last['author']}: {last['subject']}"])
        rows.append(['Commits', str(facts['commits'])])
        rows.append(['Authors', ', '.join(f'{name} ({count})' for name, count in facts['authors'][:8])])
    return {'title': 'Git', 'rows': rows, 'text': None}
