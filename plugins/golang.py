"""Go: gofmt parse errors while typing and on open (errors — a save is refused on a parse error), and in the Info
view the package, the functions, the imports, and whether gofmt would reformat the file. gofmt reads the text on
stdin, as a separate process. `go vet` is not run: it needs the whole package and a module cache.
Files: *.go.
Settings: gofmt (name or path, default "gofmt")."""

import re

from editor.lint import parse_diagnostics, run_stdin
from editor.plugin_api import Section

LANGUAGES = {'go'}
PACKAGE = re.compile(r'^package\s+(\w+)', re.MULTILINE)
FUNC = re.compile(r'^func\s+(?:\([^)]*\)\s*)?(\w+)', re.MULTILINE)
IMPORT = re.compile(r'^\s*(?:[._\w]+\s+)?"([^"]+)"', re.MULTILINE)


def _gofmt(api):
    return api.which(str(api.settings.get('gofmt', 'gofmt')))


def check(api):
    return None if _gofmt(api) else 'no gofmt: install Go (gofmt ships with it), or set gofmt in [plugins.golang]'


def _run(api, text, extra=()):
    return run_stdin(api, [_gofmt(api), '-e', *extra], text, timeout=30)


def problems(api, file, text):
    return parse_diagnostics(_run(api, text).stderr)


def on_file_changed(event, api):
    api.report(event.file, problems(api, event.file, event.data['text']))


def on_file_read(event, api):
    api.report(event.file, problems(api, event.file, api.read(event.file)))


def file_info(file, api):
    text = api.read(file)
    found = problems(api, file, text)
    formatted = _run(api, text, ('-d',)).stdout.strip()
    package = PACKAGE.search(text)
    imports = IMPORT.findall(text)
    rows = [
        ('Syntax', f'{len(found)} error(s)' if found else 'parses'),
        ('Package', package.group(1) if package else '—'),
        ('Functions', str(len(FUNC.findall(text)))),
        ('Imports', f'{len(imports)}' + (f": {', '.join(imports[:10])}" if imports else '')),
        ('gofmt', 'clean' if not formatted else 'would reformat (gofmt -d would change it)'),
    ]
    return Section('Go', rows)
