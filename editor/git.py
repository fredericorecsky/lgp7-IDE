"""Reading git: the branch, recent commits, the upstream, the changed files and a file as HEAD has it. The writes:
staging, committing, and for one file, reverting it to HEAD or stashing its changes."""

import os
import re
import subprocess
import time
from pathlib import Path

GIT_TIMEOUT_SEC = 10
# A commit runs the repo's hooks (linters, formatters), which can take a while.
COMMIT_TIMEOUT_SEC = 300
# No index refresh while reading (so the editor never takes git's lock), and never ask for credentials.
GIT_ENV = {**os.environ, 'GIT_OPTIONAL_LOCKS': '0', 'GIT_TERMINAL_PROMPT': '0'}


BLAME_HEADER = re.compile(r'[0-9a-f]{40} \d+ \d+')


class GitError(RuntimeError):
    """git answered with an error."""


def _run(repo: Path, *args: str, stdin: bytes | None = None, timeout: int = GIT_TIMEOUT_SEC) -> bytes:
    result = subprocess.run(
        ['git', '-C', str(repo), *args],
        input=stdin,
        capture_output=True,
        timeout=timeout,
        env=GIT_ENV,
        check=False,
    )
    if result.returncode != 0:
        # A failing hook explains itself on stdout as often as on stderr.
        output = (result.stderr or result.stdout).decode(errors='replace').strip()
        raise GitError(output or f'git {args[0]} failed')
    return result.stdout


def branch(repo: Path) -> str:
    """The checked-out branch (also before its first commit), or 'HEAD' when detached."""
    try:
        return _run(repo, 'symbolic-ref', '--short', '--quiet', 'HEAD').decode().strip()
    except GitError:
        return 'HEAD'


IDENT = re.compile(r'^(.*) <([^>]*)> \d+ [+-]\d{4}$')


def identity(repo: Path) -> dict | None:
    """The author and committer identities git would use for a commit here (config, then the environment);
    None when none is set."""
    try:
        lines = [_run(repo, 'var', var).decode(errors='replace').strip() for var in ('GIT_AUTHOR_IDENT', 'GIT_COMMITTER_IDENT')]
    except GitError:
        return None
    parsed = [IDENT.match(line) for line in lines]
    if not all(parsed):
        return None
    return {
        'author': {'name': parsed[0][1], 'email': parsed[0][2]},
        'committer': {'name': parsed[1][1], 'email': parsed[1][2]},
    }


def _has_commits(repo: Path) -> bool:
    try:
        _run(repo, 'rev-parse', '--verify', '--quiet', 'HEAD')
    except GitError:
        return False
    return True


def recent_commits(repo: Path, count: int = 3) -> list[dict]:
    """The branch's last commits, newest first: short hash, subject, relative date. [] in a repo with no commit."""
    try:
        out = _run(repo, 'log', f'-{count}', '--format=%h%x00%s%x00%cr').decode(errors='replace')
    except GitError:
        return []
    return [dict(zip(('hash', 'subject', 'when'), line.split('\0'))) for line in out.splitlines() if line]


def upstream(repo: Path) -> dict | None:
    """The branch's remote branch and how far it is, as git last fetched it (nothing is fetched here); None
    without one."""
    try:
        name = _run(repo, 'rev-parse', '--abbrev-ref', '--symbolic-full-name', '@{upstream}').decode().strip()
        behind, ahead = _run(repo, 'rev-list', '--left-right', '--count', '@{upstream}...HEAD').decode().split()
    except GitError:
        return None
    return {'name': name, 'ahead': int(ahead), 'behind': int(behind)}


def blame(repo: Path, relative: str) -> list[dict]:
    """Each line of the working copy with the commit that last changed it: [{line, text, hash, date, author,
    summary}]; all but line and text are None for a line not committed yet. A file git does not track is refused."""
    out = _run(repo, '--literal-pathspecs', 'blame', '--porcelain', '--', relative).decode(errors='replace')
    # Porcelain: a header '<sha> <old line> <new line> [<count>]', the commit's fields the first time it appears,
    # then the line itself after a tab.
    commits: dict[str, dict] = {}
    lines = []
    sha = None
    for row in out.split('\n'):
        if row.startswith('\t'):
            known = commits[sha]
            committed = set(sha) != {'0'}
            lines.append({
                'line': len(lines) + 1,
                'text': row[1:],
                'hash': sha[:7] if committed else None,
                'date': known.get('date') if committed else None,
                'author': known.get('author') if committed else None,
                'summary': known.get('summary') if committed else None,
            })
        elif BLAME_HEADER.match(row):
            sha = row.split(' ', 1)[0]
            commits.setdefault(sha, {})
        elif row.startswith('committer-time '):
            commits[sha]['date'] = time.strftime('%Y-%m-%d', time.localtime(int(row.split(' ')[1])))
        elif row.startswith('summary '):
            commits[sha]['summary'] = row[len('summary '):]
        elif row.startswith('author '):
            commits[sha]['author'] = row[len('author '):]
    return lines


def file_facts(repo: Path, relative: str) -> dict | None:
    """One file as git sees it: {status (porcelain code or None), tracked, ignored, last {hash, date, author,
    subject} or None, commits, authors [(name, commits)] most first}; None when git cannot answer."""
    try:
        status = _run(repo, '--literal-pathspecs', 'status', '--porcelain=v1', '--ignored', '--', relative).decode()
        tracked = bool(_run(repo, '--literal-pathspecs', 'ls-files', '--', relative).strip())
    except GitError:
        return None
    code = status[:2] if status else None
    facts = {'status': None if code == '!!' else code, 'tracked': tracked, 'ignored': code == '!!', 'last': None, 'commits': 0, 'authors': []}
    if tracked and _has_commits(repo):
        last = _run(repo, '--literal-pathspecs', 'log', '-1', '--format=%h%x00%cs%x00%an%x00%s', '--', relative).decode().strip()
        if last:
            facts['last'] = dict(zip(('hash', 'date', 'author', 'subject'), last.split('\0')))
            facts['commits'] = int(_run(repo, '--literal-pathspecs', 'rev-list', '--count', 'HEAD', '--', relative).decode())
            summary = _run(repo, '--literal-pathspecs', 'shortlog', '-sn', 'HEAD', '--', relative).decode()
            facts['authors'] = [(name.strip(), int(count)) for count, name in (line.strip().split('\t', 1) for line in summary.splitlines() if '\t' in line)]
    return facts


def ignored(repo: Path, relatives: list[str]) -> set[str]:
    """Which of these paths git ignores (.gitignore and the like), in one call; empty when git cannot say."""
    if not relatives:
        return set()
    result = subprocess.run(
        ['git', '-C', str(repo), 'check-ignore', '--stdin', '-z'],
        input='\0'.join(relatives).encode() + b'\0', capture_output=True, timeout=GIT_TIMEOUT_SEC, env=GIT_ENV, check=False,
    )
    # 0: some are ignored, 1: none are; anything else (not a repository) says nothing.
    if result.returncode not in (0, 1):
        return set()
    return {path.decode(errors='replace') for path in result.stdout.split(b'\0') if path}


def _worktree_blocks(repo: Path) -> list[list[str]]:
    """The blocks of `git worktree list --porcelain` (one per worktree, the main one first); [] when git cannot say."""
    try:
        out = _run(repo, 'worktree', 'list', '--porcelain').decode(errors='replace')
    except (GitError, subprocess.TimeoutExpired):
        return []
    return [block.splitlines() for block in out.strip().split('\n\n') if block.strip()]


def _block_path(lines: list[str]) -> Path | None:
    return next((Path(line[len('worktree '):]) for line in lines if line.startswith('worktree ')), None)


def linked_worktrees(repo: Path) -> list[Path]:
    """The other worktrees of a repository (`git worktree add`), wherever they are; [] when there are none or git
    cannot say. Missing (prunable) ones are left out."""
    found = []
    for lines in _worktree_blocks(repo):
        path = _block_path(lines)
        if path and not any(line.startswith('prunable') for line in lines):
            found.append(path)
    return [path for path in found if path.resolve() != repo.resolve()]


def worktree_place(repo: Path) -> dict | None:
    """Where this checkout sits among its repository's worktrees: {'kind': 'main'} for the main worktree, or
    {'kind': 'linked', 'main': path of the main worktree} for one made with `git worktree add`; None when git
    cannot say."""
    blocks = _worktree_blocks(repo)
    main = _block_path(blocks[0]) if blocks else None
    if main is None:
        return None
    if main.resolve() == repo.resolve():
        return {'kind': 'main'}
    return {'kind': 'linked', 'main': str(main)}


def changes(repo: Path) -> list[dict]:
    """Every changed or untracked file, as `git status --porcelain`'s two-letter code and its path."""
    fields = _run(repo, 'status', '--porcelain=v1', '-z', '--untracked-files=all').split(b'\0')
    found = []
    index = 0
    while index < len(fields):
        field = fields[index]
        index += 1
        if not field:
            continue
        code = field[:2].decode()
        if code[0] in 'RC':
            index += 1  # a rename or copy is followed by its original path
        found.append({'code': code, 'path': field[3:].decode(errors='replace')})
    return found


def head_version(repo: Path, relative: str) -> bytes | None:
    """The file as HEAD has it, or None when HEAD has no such file (a new file, or no commit yet)."""
    if not _has_commits(repo) or not _run(repo, 'ls-tree', '--name-only', 'HEAD', '--', relative).strip():
        return None
    return _run(repo, 'show', f'HEAD:{relative}')


def stage(repo: Path, relative: str) -> None:
    """Stage one file as it is now (a deleted file stages its removal). The path is literal, never a pattern."""
    _run(repo, '--literal-pathspecs', 'add', '--', relative)


def stage_tracked(repo: Path) -> None:
    """Stage every change to tracked files (`git add -u`): edits and removals, never untracked files."""
    _run(repo, 'add', '--update')


def stage_all(repo: Path) -> None:
    """Stage everything: edits, removals and new files (`git add --all`); ignored files stay out."""
    _run(repo, 'add', '--all')


def revert(repo: Path, relative: str) -> None:
    """The file back to HEAD, in the index and on disk: its changes are lost. A file HEAD lacks is refused."""
    if head_version(repo, relative) is None:
        raise GitError(f'{relative} is not in HEAD: nothing to revert to')
    _run(repo, '--literal-pathspecs', 'restore', '--source=HEAD', '--staged', '--worktree', '--', relative)


def stash(repo: Path, relative: str) -> str:
    """Stash the file's changes (staged and not) and put it back as HEAD has it; the stash's message. The stash
    stack is the repository's, shared by all its worktrees: the message names the file to find it again."""
    message = f'editor: {relative}'
    _run(repo, '--literal-pathspecs', 'stash', 'push', '--include-untracked', '--message', message, '--', relative)
    return message


def rm(repo: Path, relative: str) -> None:
    """git rm: the file out of the index and off disk. An untracked file is simply unlinked — git has nothing to
    remove. The path is literal, never a pattern."""
    if _run(repo, 'ls-files', '--', relative).strip():
        _run(repo, '--literal-pathspecs', 'rm', '-f', '--', relative)
    else:
        (repo / relative).unlink(missing_ok=True)


def ignore(repo: Path, relative: str) -> bool:
    """Append /<relative> to the repo's .gitignore unless it is already there; True when a line was added. Only
    untracked files become ignored — a tracked file stays tracked."""
    gitignore = repo / '.gitignore'
    line = f'/{relative}'
    lines = gitignore.read_text(encoding='utf-8').splitlines() if gitignore.exists() else []
    if line in lines:
        return False
    with gitignore.open('a', encoding='utf-8') as stream:
        if lines and lines[-1].strip():
            stream.write('\n')
        stream.write(line + '\n')
    return True


def mv(repo: Path, relative: str, new_relative: str) -> None:
    """git mv for a tracked file, a plain move (with the target's folders made) for an untracked one."""
    if _run(repo, 'ls-files', '--', relative).strip():
        _run(repo, '--literal-pathspecs', 'mv', '--', relative, new_relative)
    else:
        target = repo / new_relative
        target.parent.mkdir(parents=True, exist_ok=True)
        os.replace(repo / relative, target)


def commit(repo: Path, message: str, only: list[str] | None = None) -> str:
    """Commit what is staged, with the user's own identity and hooks; the new commit's short hash. With only, commit
    just those paths (as staged), leaving anything else staged for later."""
    if not message.strip():
        raise GitError('empty commit message')
    paths = ['--only', '--', *only] if only else []
    _run(repo, '--literal-pathspecs', 'commit', '--file=-', *paths, stdin=message.encode(), timeout=COMMIT_TIMEOUT_SEC)
    return _run(repo, 'rev-parse', '--short', 'HEAD').decode().strip()
