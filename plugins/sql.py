"""SQL: PostgreSQL syntax while typing and on save, with PostgreSQL's own parser (pglast: libpg_query, the parser
of PostgreSQL 18 in pglast 8), and the statements a file holds in the Info view.

pglast lives in the plugins' venv, never in the editor's: each check runs helpers/sql_parse.py with that venv's
Python as a separate process (text on stdin, JSON out), so the package stays out of the server and a crash fails
one check only. The plugin is unavailable until the venv exists: make plugins-venv, then set python.
Syntax only: names, types and permissions need a database and are not checked. psql meta-commands (lines starting
with a backslash) are left out of the parse. Templated SQL (Jinja, dbt: {{ }}, {% %}) is not SQL until rendered:
it is not checked, and says so. Python format placeholders ({name}) are filled with an identifier of the same
length for the parse, so positions stay right.
Settings: python (the plugins' venv Python, e.g. ".venv-plugins/bin/python", as make plugins-venv prints it).
"""

import json
import re
from pathlib import Path

from editor.plugin_api import Problem, Section, Verdict

LANGUAGES = {'sql'}
HELPER = Path(__file__).resolve().parent / 'helpers' / 'sql_parse.py'
# A parse statement's node name, as SQL words: SelectStmt -> SELECT, CreateTableAsStmt -> CREATE TABLE AS.
WORDS = re.compile(r'(?<!^)(?=[A-Z])')
TEMPLATE = re.compile(r'\{\{|\{%')
PLACEHOLDER = re.compile(r'\{[A-Za-z_]\w*\}')


def _python(api):
    configured = api.settings.get('python')
    return api.which(str(Path(configured).expanduser())) if configured else None


def check(api):
    if not _python(api):
        return 'no plugins Python: run make plugins-venv, then set python in [plugins.sql] of settings.user.toml'
    result = api.run([_python(api), '-I', str(HELPER)], input='SELECT 1', timeout=15)
    return None if result.returncode == 0 else f'the plugins venv cannot parse: {result.stderr.strip()[-200:]}'


def _parse(api, text):
    """The helper's answer for the text, psql meta-commands blanked (line numbers kept)."""
    sql = re.sub(r'^\s*\\.*$', '', text, flags=re.MULTILINE)
    sql = PLACEHOLDER.sub(lambda found: 'p' + '_' * (len(found.group(0)) - 1), sql)
    result = api.run([_python(api), '-I', str(HELPER)], input=sql, timeout=15)
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip()[-300:] or 'sql_parse failed')
    return json.loads(result.stdout)


def _position(text, offset):
    """(line, column), 1-based, of a byte offset into the UTF-8 text."""
    before = text.encode()[:offset].decode(errors='ignore')
    return before.count('\n') + 1, len(before) - (before.rfind('\n') + 1) + 1


def problems(api, text):
    if TEMPLATE.search(text):
        return []
    error = _parse(api, text)['error']
    if not error:
        return []
    line, column = _position(text, error['offset'])
    return [Problem(line=line, column=column, message=error['message'])]


def before_save(file, text, api):
    return Verdict(problems=problems(api, text))


def on_file_changed(event, api):
    api.report(event.file, problems(api, event.data['text']))


def file_info(file, api):
    text = api.read(file)
    if TEMPLATE.search(text):
        return Section('SQL', [('Syntax', 'templated (Jinja/dbt): not checked until rendered')])
    parsed = _parse(api, text)
    rows = [('Parser', f"PostgreSQL {parsed['postgres']} (pglast {parsed['pglast']})")]
    if parsed['error']:
        line, column = _position(text, parsed['error']['offset'])
        rows.append(('Syntax', f"line {line}, column {column}: {parsed['error']['message']}"))
        return Section('SQL', rows)
    kinds = {}
    for statement in parsed['statements']:
        kind = WORDS.sub(' ', statement['kind'].removesuffix('Stmt')).upper()
        kinds[kind] = kinds.get(kind, 0) + 1
    rows += [
        ('Syntax', 'parses'),
        ('Statements', str(len(parsed['statements']))),
        ('Kinds', ', '.join(f'{kind} × {count}' for kind, count in sorted(kinds.items(), key=lambda item: -item[1])) or 'none'),
    ]
    if re.search(r'^\s*\\', text, re.MULTILINE):
        rows.append(('psql meta-commands', 'present, left out of the parse'))
    placeholders = sorted(set(PLACEHOLDER.findall(text)))
    if placeholders:
        rows.append(('Placeholders', f"{', '.join(placeholders)} (filled with an identifier for the parse)"))
    return Section('SQL', rows)
