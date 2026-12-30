"""Turning what a client sends (a worktree name, a relative path) into a real path, or refusing."""

from pathlib import Path

from editor.worktrees import Worktrees


class PathRefused(ValueError):
    """The path is not one the editor may touch."""


def worktree_dir(worktrees: Worktrees, name: str) -> Path:
    """The folder of a known worktree; anything else is refused."""
    if name not in worktrees.names:
        raise PathRefused(f'unknown worktree {name!r}')
    return (worktrees.root / name).resolve()


def worktree_name_of(worktrees: Worktrees, name_or_path: str) -> str | None:
    """A worktree by picker name, or by absolute path (the default_worktree setting takes either): the name, or
    None when nothing matches."""
    value = str(name_or_path or '').strip()
    if not value:
        return None
    if value in worktrees.names:
        return value
    try:
        wanted = Path(value).expanduser().resolve()
    except OSError:
        return None
    for name in worktrees.names:
        try:
            if (worktrees.root / name).resolve() == wanted:
                return name
        except OSError:
            continue
    return None


def resolve_in(base: Path, relative: str) -> Path:
    """`relative` inside `base`, symlinks resolved; refused if it leaves `base` or reaches into `.git`."""
    if '\x00' in relative:
        raise PathRefused('null byte in path')
    candidate = (base / relative).resolve()
    if candidate != base and base not in candidate.parents:
        raise PathRefused(f'{relative!r} is outside the worktree')
    if '.git' in candidate.relative_to(base).parts:
        raise PathRefused(f'{relative!r} is inside .git')
    return candidate
