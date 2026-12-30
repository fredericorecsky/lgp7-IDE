"""Reading a file as text or as raw bytes, replacing a text file's contents, creating a file or a folder, deleting."""

import hashlib
import os
import shutil
import tempfile
from pathlib import Path

from editor.paths import PathRefused

SNIFF_BYTES = 8192

# What the browser renders itself, by extension. Anything else that is not text is not served raw.
RENDERABLE = {
    '.png': 'image/png',
    '.jpg': 'image/jpeg',
    '.jpeg': 'image/jpeg',
    '.gif': 'image/gif',
    '.webp': 'image/webp',
    '.avif': 'image/avif',
    '.bmp': 'image/bmp',
    '.ico': 'image/x-icon',
    '.svg': 'image/svg+xml',
    '.pdf': 'application/pdf',
    '.mp3': 'audio/mpeg',
    '.wav': 'audio/wav',
    '.ogg': 'audio/ogg',
    '.mp4': 'video/mp4',
    '.webm': 'video/webm',
}


class NotText(ValueError):
    """The file is binary, not UTF-8, or too large to edit."""


class VersionConflict(ValueError):
    """The file changed on disk since it was read."""


def version_of(path: Path) -> str:
    """A token that changes whenever the file does: its modification time, size and a content hash —
    some filesystems timestamp coarsely enough that a quick same-size rewrite keeps the old time."""
    stat = path.stat()
    digest = hashlib.sha256(path.read_bytes()).hexdigest()[:16]
    return f'{stat.st_mtime_ns}-{stat.st_size}-{digest}'


def read_text(path: Path, max_bytes: int) -> dict:
    """The file's text, its version, and the line ending it uses."""
    if path.stat().st_size > max_bytes:
        raise NotText(f'larger than {max_bytes} bytes')
    data = path.read_bytes()
    if b'\0' in data[:SNIFF_BYTES]:
        raise NotText('binary')
    try:
        text = data.decode('utf-8')
    except UnicodeDecodeError as error:
        raise NotText('not UTF-8') from error
    return {'text': text, 'version': version_of(path), 'newline': '\r\n' if '\r\n' in text else '\n'}


def renderable_type(path: Path) -> str | None:
    """The content type the browser renders this file as, or None."""
    return RENDERABLE.get(path.suffix.lower())


def write_text(path: Path, text: str, expected_version: str) -> str:
    """Replace an existing file's contents atomically, keeping its mode; refused if it changed since it was read."""
    if not path.is_file():
        raise FileNotFoundError(path)
    if version_of(path) != expected_version:
        raise VersionConflict(f'{path.name} changed on disk since it was opened')
    mode = path.stat().st_mode
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=f'.{path.name}.', suffix='.tmp')
    try:
        with os.fdopen(handle, 'w', encoding='utf-8', newline='') as stream:
            stream.write(text)
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise
    return version_of(path)


def create_text(path: Path, text: str) -> str:
    """Create a new file, and the folders it needs; refused (FileExistsError) if the path already exists."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('x', encoding='utf-8', newline='') as stream:
        stream.write(text)
    return version_of(path)


def delete_path(base: Path, path: Path, recursive: bool) -> bool:
    """Delete a file or a link (the link, never what it points to), or a folder with everything in it when
    recursive; the worktree itself is refused. True when it was a folder."""
    if path == base:
        raise PathRefused('the worktree itself cannot be deleted')
    if path.is_dir() and not path.is_symlink():
        if not recursive:
            raise ValueError(f'{path.name} is a folder: deleting it needs recursive')
        shutil.rmtree(path)
        return True
    path.unlink()
    return False


def create_folder(path: Path) -> None:
    """Create a folder, and the folders it needs; refused (FileExistsError) if the path already exists."""
    path.mkdir(parents=True)
