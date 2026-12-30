"""Ruff: lint Python with the worktree's own ruff configuration, when it has one.

Quiet unless a ruff.toml, .ruff.toml or a pyproject.toml with [tool.ruff] sits between the file and the worktree's
top. The ruff run is the worktree's own when it has one (the venvs setting: .venv/bin/ruff, venv/bin/ruff), so the
version the project pins applies; else the plugins' environment's ruff (plugins/.venv/bin/ruff, made by
`uv sync --project plugins`) or the configured fallback.
It runs `ruff check` and `ruff format` on the text through stdin, from the worktree's top, so the repository's
configuration and exclusions apply: --no-cache (no .ruff_cache is written), never --fix, nothing written.

Violations are warnings (amber underline), while typing, on save and on open; a save is never refused. By default
only lines changed against HEAD are underlined, as pre-commit hooks often check them (scope "changed"; "file" for
all). Syntax errors are left to python_syntax. The Info view: the configuration used, the ruff run against the
version the repository pins, violations by rule (whole file and changed lines), fixable ones, whether ruff format
would change the file, and ruff's own notes on the configuration.
The selection menu offers "Ruff: fix the selection": ruff's safe fixes on the unsaved text, of which only the
changes touching the selected lines are applied, into the editor (unsaved, undoable); nothing is written.
Settings: binary (the fallback ruff, e.g. plugins/.venv/bin/ruff), scope ("changed" or "file"), venvs (paths
inside the worktree tried first, default [".venv/bin/ruff", "venv/bin/ruff"]).
"""

import difflib
import json
import re
import tomllib
from pathlib import Path

from editor.plugin_api import PLUGINS_DIR, Problem, Section, Verdict

LANGUAGES = {'python'}
CONFIGS = ('ruff.toml', '.ruff.toml', 'pyproject.toml')
PIN = re.compile(r'^ruff==([\w.]+)', re.MULTILINE)


def _top(file):
    """The worktree's top folder: the file's path minus its path inside the worktree."""
    return Path(str(file.absolute)[: -len(file.path)].rstrip('/'))


def _config(file):
    """The ruff configuration that applies to the file, nearest first, or None."""
    top = _top(file)
    folder = file.absolute.parent
    while True:
        for name in CONFIGS:
            path = folder / name
            if path.is_file():
                if name != 'pyproject.toml':
                    return path
                try:
                    if 'ruff' in tomllib.loads(path.read_text(encoding='utf-8')).get('tool', {}):
                        return path
                except (tomllib.TOMLDecodeError, UnicodeDecodeError):
                    pass
        if folder == top or folder.parent == folder:
            return None
        folder = folder.parent


def _ruff(file, api):
    """(path, where from): the worktree's own ruff, else the configured one."""
    for candidate in api.settings.get('venvs', ['.venv/bin/ruff', 'venv/bin/ruff']):
        local = _top(file) / candidate
        if local.is_file():
            return str(local), 'the worktree venv'
    configured = api.settings.get('binary')
    if configured:
        found = api.which(str(Path(configured).expanduser()))
        if found:
            return found, 'the configured binary'
    fallback = PLUGINS_DIR / '.venv' / 'bin' / 'ruff'
    return (str(fallback), 'the plugins environment') if fallback.is_file() else (None, None)


def _run(api, file, ruff, *args, text):
    return api.run([ruff, *args, '--no-cache', '--force-exclude', '--stdin-filename', file.path, '-'], cwd=_top(file), input=text, timeout=20)


def _violations(api, file, ruff, text):
    result = _run(api, file, ruff, 'check', '--output-format', 'json', text=text)
    if result.returncode not in (0, 1):
        raise RuntimeError(result.stderr.strip()[-300:] or 'ruff check failed')
    return [found for found in json.loads(result.stdout or '[]') if found.get('code') and found['code'] != 'invalid-syntax']


def _changed_lines(api, file, text):
    """Lines of the text that differ from HEAD (all of them for a file HEAD lacks), as git's hook would see them."""
    head = api.run(['git', '--literal-pathspecs', 'show', f'HEAD:{file.path}'], cwd=_top(file), timeout=10)
    if head.returncode != 0:
        return set(range(1, text.count('\n') + 2))
    changed = set()
    matcher = difflib.SequenceMatcher(None, head.stdout.splitlines(), text.splitlines(), autojunk=False)
    for tag, _, _, start, end in matcher.get_opcodes():
        if tag != 'equal':
            changed.update(range(start + 1, end + 1))
    return changed


def problems(api, file, text):
    if not _config(file):
        return []
    ruff, _ = _ruff(file, api)
    if not ruff:
        return []
    found = _violations(api, file, ruff, text)
    if api.settings.get('scope', 'changed') == 'changed':
        changed = _changed_lines(api, file, text)
        found = [violation for violation in found if violation['location']['row'] in changed]
    return [
        Problem(
            line=violation['location']['row'],
            column=violation['location']['column'],
            end_line=violation['end_location']['row'],
            end_column=violation['end_location']['column'],
            message=f"{violation['code']} {violation['message']}" + (' (fixable)' if violation.get('fix') else ''),
            severity='warning',
        )
        for violation in found
    ]


def before_save(file, text, api):
    return Verdict(problems=problems(api, file, text))


def on_file_changed(event, api):
    api.report(event.file, problems(api, event.file, event.data['text']))


def on_file_read(event, api):
    api.report(event.file, problems(api, event.file, api.read(event.file)))


def file_info(file, api):
    config = _config(file)
    if not config:
        return None
    ruff, source = _ruff(file, api)
    rows = [('Configuration', str(config.relative_to(_top(file))))]
    if not ruff:
        return Section('Ruff', rows + [('Ruff', 'none: no venv/bin/ruff in the worktree and no binary set (uv sync --project plugins makes plugins/.venv)')])
    version = api.run([ruff, '--version'], timeout=10).stdout.strip().split()[-1]
    pinned = _pinned(_top(file))
    rows.append(('Ruff', f'{version} from {source}' + (f'; the repository pins {pinned}' if pinned else '') + (' (differs)' if pinned and pinned != version else '')))
    text = api.read(file)
    found = _violations(api, file, ruff, text)
    changed = _changed_lines(api, file, text)
    on_changed = [violation for violation in found if violation['location']['row'] in changed]
    rows.append(('Violations', f'{len(found)} in the file, {len(on_changed)} on changed lines, {sum(bool(v.get("fix")) for v in found)} fixable'))
    by_code = {}
    for violation in found:
        by_code[violation['code']] = by_code.get(violation['code'], 0) + 1
    if by_code:
        rows.append(('By rule', ', '.join(f'{code} × {count}' for code, count in sorted(by_code.items(), key=lambda item: -item[1]))))
    formatted = _run(api, file, ruff, 'format', text=text)
    rows.append(('ruff format', '—' if formatted.returncode != 0 else 'leaves it as is' if formatted.stdout == text else 'would change it'))
    notes = [line.removeprefix('warning: ').strip() for line in _run(api, file, ruff, 'check', '--output-format', 'json', text=text).stderr.splitlines() if line.startswith('warning:')]
    sections = [Section('Ruff', rows)]
    if found:
        sections.append(Section('Ruff violations', [(f"line {v['location']['row']}", f"{v['code']} {v['message']}") for v in found[:50]]))
    if notes:
        sections.append(Section('Ruff on the configuration', text='\n'.join(notes)))
    return sections


def _pinned(top):
    """The ruff version the repository pins in a requirements file (top level or one folder down), or None."""
    for path in [*top.glob('requirements*.txt'), *top.glob('*/requirements*.txt')]:
        found = PIN.search(path.read_text(encoding='utf-8', errors='replace'))
        if found:
            return found.group(1)
    return None


def actions(file, api):
    return [('fix', 'Ruff: fix the selection')] if _config(file) and _ruff(file, api)[0] else []


def run_action(name, file, text, lines, api):
    """Ruff's safe fixes, kept only where they touch the selected lines (all of them without a selection)."""
    ruff, _ = _ruff(file, api)
    result = _run(api, file, ruff, 'check', '--fix', '--output-format', 'concise', text=text)
    if result.returncode not in (0, 1) or not result.stdout:
        return None
    fixed = result.stdout
    if lines is None:
        return Verdict(text=fixed)
    first, last = lines
    before, after = text.splitlines(keepends=True), fixed.splitlines(keepends=True)
    inside = lambda index: first <= index + 1 <= last  # noqa: E731 - a 0-based line of the text, in the selection
    out = []
    for tag, start, end, new_start, new_end in difflib.SequenceMatcher(None, before, after, autojunk=False).get_opcodes():
        if tag == 'equal':
            out += after[new_start:new_end]
        elif tag == 'delete' or (tag == 'replace' and end - start == new_end - new_start):
            # Line by line: a selected line takes the fix, any other stays as it was.
            for offset, index in enumerate(range(start, end)):
                fixed_line = after[new_start + offset:new_start + offset + 1] if tag == 'replace' else []
                out += fixed_line if inside(index) else before[index:index + 1]
        else:
            # An insertion, or a replacement of a different size: taken whole when it touches the selection.
            touches = any(inside(index) for index in range(start, end)) if end > start else first <= start + 1 <= last + 1
            out += after[new_start:new_end] if touches else before[start:end]
    return Verdict(text=''.join(out))
