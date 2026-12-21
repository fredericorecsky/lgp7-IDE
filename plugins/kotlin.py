"""Kotlin: kotlinc on the text, in a temp file outside the worktree (kotlinc needs a file), while typing and on
open. Compile errors refuse a save. Gradle scripts (*.kts) are skipped: they are not plain Kotlin. The Info view:
the package, the classes and functions, and whether it compiles. Compiling is slow, so this plugin's calls get a
longer timeout.
Files: *.kt, *.kts (language kotlin; .kts is skipped).
Settings: kotlinc (name or path, default "kotlinc")."""

import re

from editor.lint import parse_diagnostics, run_tempfile
from editor.plugin_api import Section

LANGUAGES = {'kotlin'}
TIMEOUT_SEC = 180
PACKAGE = re.compile(r'^package\s+([\w.]+)', re.MULTILINE)
DECL = re.compile(r'^\s*(?:(?:public|private|internal|abstract|open|data|sealed|enum|annotation)\s+)*(?:class|object|interface|fun)\s+(\w+)', re.MULTILINE)
IMPORT = re.compile(r'^\s*import\s+([\w.]+)', re.MULTILINE)


def _kotlinc(api):
    return api.which(str(api.settings.get('kotlinc', 'kotlinc')))


def check(api):
    return None if _kotlinc(api) else 'no kotlinc: install the Kotlin compiler, or set kotlinc in [plugins.kotlin]'


def _wants(file):
    return not file.path.endswith('.kts')


def problems(api, file, text):
    if not _wants(file):
        return []
    result = run_tempfile(api, _kotlinc(api), '.kt', text, args=('-nowarn',), timeout=TIMEOUT_SEC)
    return parse_diagnostics(result.stderr)


def on_file_changed(event, api):
    if _wants(event.file):
        api.report(event.file, problems(api, event.file, event.data['text']))


def on_file_read(event, api):
    if _wants(event.file):
        api.report(event.file, problems(api, event.file, api.read(event.file)))


def file_info(file, api):
    if not _wants(file):
        return None
    text = api.read(file)
    found = problems(api, file, text)
    package = PACKAGE.search(text)
    decls = DECL.findall(text)
    imports = IMPORT.findall(text)
    rows = [
        ('Compiles', f'{len(found)} error(s)' if found else 'yes'),
        ('Package', package.group(1) if package else '—'),
        ('Declarations', f'{len(decls)}' + (f": {', '.join(decls[:10])}" if decls else '')),
        ('Imports', f'{len(imports)}' + (f": {', '.join(imports[:10])}" if imports else '')),
    ]
    return Section('Kotlin', rows)
