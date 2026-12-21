"""Lua: luac -p (parse only) on the text, in a temp file outside the worktree (luac needs a file name), while
typing and on open. Parse errors refuse a save. The Info view: the assignments, calls and whether it parses.
Files: *.lua.
Settings: luac (name or path, default "luac")."""

import re

from editor.lint import parse_diagnostics, run_tempfile
from editor.plugin_api import Section

LANGUAGES = {'lua'}
ASSIGN = re.compile(r'^\s*(?:local\s+)?([A-Za-z_]\w*)\s*=', re.MULTILINE)
CALL = re.compile(r'\b([A-Za-z_]\w*)\s*\(')


def _luac(api):
    return api.which(str(api.settings.get('luac', 'luac')))


def check(api):
    return None if _luac(api) else 'no luac: install Lua (luac ships with it), or set luac in [plugins.lua]'


def problems(api, file, text):
    result = run_tempfile(api, _luac(api), '.lua', text, args=('-p',), timeout=30)
    return parse_diagnostics(result.stderr)


def on_file_changed(event, api):
    api.report(event.file, problems(api, event.file, event.data['text']))


def on_file_read(event, api):
    api.report(event.file, problems(api, event.file, api.read(event.file)))


def file_info(file, api):
    text = api.read(file)
    found = problems(api, file, text)
    assignments = {name for name in ASSIGN.findall(text) if name not in ('if', 'for', 'while', 'function')}
    calls = {name for name in CALL.findall(text) if name not in ('if', 'for', 'while', 'function', 'return', 'local')}
    rows = [
        ('Syntax', f'{len(found)} error(s)' if found else 'parses'),
        ('Top-level names', f'{len(assignments)}' + (f": {', '.join(sorted(assignments)[:10])}" if assignments else '')),
        ('Calls', f'{len(calls)} distinct' + (f": {', '.join(sorted(calls)[:10])}" if calls else '')),
    ]
    return Section('Lua', rows)
