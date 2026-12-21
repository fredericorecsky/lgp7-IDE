"""Shared pieces for the syntax-checking plugins (golang, c_cpp, lua, kotlin): run an external checker on a text
held in memory (on stdin, or in a temp file for checkers that need one) and turn its stderr into Problems.

Each plugin names its program and its check() says why when the program is not installed — then the plugin never
runs. The editor itself stays standard library; the checkers are separate processes, like the plugins' helpers.
"""

import re
import tempfile
from pathlib import Path

from editor.plugin_api import Problem, RunResult

# gcc/clang: "<stdin>:1:21: error: msg" (also "fatal error:"), "note:" lines follow their error.
# kotlinc:   "/tmp/.../source.kt:1:21: error: msg"
WITH_KIND_COL = re.compile(r'^(?P<where>[^:\n]+):(?P<line>\d+):(?P<col>\d+):\s*(?:(?P<fatal>fatal)\s+)?(?P<kind>error|warning|note|info)\s*:\s*(?P<msg>.*)$', re.IGNORECASE)
# Without a column: "file.c:12: error: msg".
WITH_KIND = re.compile(r'^(?P<where>[^:\n]+):(?P<line>\d+):\s*(?:(?P<fatal>fatal)\s+)?(?P<kind>error|warning)\s*:\s*(?P<msg>.*)$', re.IGNORECASE)
# gofmt: "<standard input>:3:1: msg" — a column but no severity word; a parse error.
BARE_COL = re.compile(r'^(?P<where>[^:\n]+):(?P<line>\d+):(?P<col>\d+):\s*(?P<msg>.*)$')
# luac: "luac: source.lua:3: syntax error near 'x'" — no column, no severity word.
BARE = re.compile(r'^(?P<where>luac[^:\n]*):\s*(?P<file>[^:\n]+):(?P<line>\d+):\s*(?P<msg>.*)$', re.IGNORECASE)
# A temp-file checker names the file we gave it; a stdin checker names stdin. Both mean "our text".
OURS = re.compile(r'stdin|standard input|source\.[a-z]+', re.IGNORECASE)
SKIP = ('In file included from', 'In function', 'In member function', 'In lambda', 'At top level', 'from ')


def parse_diagnostics(stderr: str) -> list[Problem]:
    """A checker's stderr as problems. Lines that carry a severity word are errors/warnings (notes are skipped,
    they only explain one); gofmt/luac lines without one are errors when they point at our text. Line and column
    are 1-based, as the editor wants them."""
    problems = []
    for line in stderr.splitlines():
        line = line.strip()
        if not line or line.startswith(SKIP):
            continue
        found = WITH_KIND_COL.match(line) or WITH_KIND.match(line)
        if found:
            groups = found.groupdict()
            kind = groups['kind'].lower()
            if kind in ('note', 'info'):
                continue
            problems.append(Problem(line=int(groups['line']), column=int(groups.get('col') or 1),
                                    message=groups['msg'].strip(),
                                    severity='warning' if kind == 'warning' else 'error'))
            continue
        found = BARE.match(line)
        if found:
            problems.append(Problem(line=int(found.group('line')), message=found.group('msg').strip()))
            continue
        found = BARE_COL.match(line)
        if found and OURS.search(found.group('where')):
            problems.append(Problem(line=int(found.group('line')), column=int(found.group('col')), message=found.group('msg').strip()))
    return problems


def run_stdin(api, argv: list[str], text: str, timeout: float = 30) -> RunResult:
    """Run a checker that reads the text on stdin (`-` or no file argument)."""
    return api.run(argv, input=text, timeout=timeout)


def run_tempfile(api, program: str, suffix: str, text: str, args: tuple = (), timeout: float = 120, cwd: Path | None = None) -> RunResult:
    """Run a checker that needs a real file: the text goes to a temp file outside the worktree, never into it."""
    with tempfile.TemporaryDirectory(prefix='lgp7-lint-') as folder:
        folder = Path(folder)
        source = folder / f'source{suffix}'
        source.write_text(text, encoding='utf-8')
        return api.run([program, *args, str(source)], cwd=cwd or folder, timeout=timeout)
