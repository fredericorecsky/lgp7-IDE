"""One folder of a worktree, as the file tree shows it."""

from pathlib import Path


def list_folder(folder: Path, base: Path) -> list[dict]:
    """The folder's entries, folders first, then by name; `.git` is left out, symlinks count as files."""
    entries = [
        {'name': child.name, 'path': child.relative_to(base).as_posix(), 'dir': child.is_dir() and not child.is_symlink()}
        for child in folder.iterdir()
        if child.name != '.git'
    ]
    return sorted(entries, key=lambda entry: (not entry['dir'], entry['name'].lower()))
