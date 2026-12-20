"""The worktrees: every git checkout under the root, found once and found again on request, then the plain folders
the settings list (no git: no changes, no staging)."""

from pathlib import Path

from editor import git


def find_worktrees(root: Path, max_depth: int, exclude: frozenset[str]) -> list[str]:
    """Each checkout's path relative to the root ('.' for the root itself), sorted.

    The search stops at a checkout (no repositories inside repositories), at `max_depth` folders deep, and skips
    hidden folders, symlinked folders and the folder names in `exclude`. Each checkout's linked worktrees (`git
    worktree add`) are asked of git and added when they are under the root, however deep.
    """
    found = []
    _collect(root, root, 0, max_depth, exclude, found)
    resolved = root.resolve()
    for checkout in list(found):
        for linked in git.linked_worktrees(root / checkout):
            linked = linked.resolve()
            if resolved in linked.parents and not set(linked.relative_to(resolved).parts) & exclude:
                name = linked.relative_to(resolved).as_posix()
                if name not in found:
                    found.append(name)
    return sorted(found)


def _collect(root: Path, folder: Path, depth: int, max_depth: int, exclude: frozenset[str], found: list[str]) -> None:
    if (folder / '.git').exists():
        found.append(folder.relative_to(root).as_posix() or '.')
        return
    if depth == max_depth:
        return
    for child in sorted(folder.iterdir()):
        if child.is_dir() and not child.is_symlink() and not child.name.startswith('.') and child.name not in exclude:
            _collect(root, child, depth + 1, max_depth, exclude, found)


def find_directories(root: Path, wanted: tuple[str, ...], exclude: frozenset[str]) -> list[str]:
    """The listed folders that exist under the root, in the listed order; never a symlink, never under `exclude`."""
    found = []
    for name in wanted:
        folder = root / name
        if not folder.is_dir() or folder.is_symlink() or set(Path(name).parts) & exclude:
            continue
        resolved = folder.resolve()
        if resolved != root and root in resolved.parents:
            found.append(resolved.relative_to(root).as_posix())
    return found


class Worktrees:
    """The known worktrees. Searching the root takes a moment, so it happens at start and on refresh() only."""

    def __init__(self, root: Path, max_depth: int, exclude: frozenset[str], directories: tuple[str, ...] = ()):
        self.root = root
        self._max_depth = max_depth
        self._exclude = exclude
        self._wanted_directories = directories
        self.names: list[str] = []
        self.directories: frozenset[str] = frozenset()
        self.refresh()

    def reroot(self, root: Path) -> list[str]:
        """Another root (the first-run setup chose it): searched at once."""
        self.root = root
        return self.refresh()

    def refresh(self) -> list[str]:
        if self.root is None:  # first run: no root chosen yet, nothing searched
            self.names, self.directories = [], frozenset()
            return self.names
        checkouts = find_worktrees(self.root, self._max_depth, self._exclude)
        directories = [name for name in find_directories(self.root, self._wanted_directories, self._exclude) if name not in checkouts]
        self.directories = frozenset(directories)
        self.names = checkouts + directories
        return self.names
