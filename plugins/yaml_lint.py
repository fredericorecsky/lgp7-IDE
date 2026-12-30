"""YAML: yamllint while typing and when a file opens (syntax errors as errors, style as warnings; a save is never
refused), and in the Info view the documents and their top-level keys.

yamllint lives in the plugins' environment (plugins/.venv, made by `uv sync --project plugins`): each check runs
helpers/yaml_check.py with that environment's Python, text on stdin, as a separate process. The repository's own
.yamllint (or .yamllint.yaml/.yml) between the file and the worktree's top is used; without one, yamllint's
"relaxed" preset. Loading is PyYAML's safe loader: no tag is run.
Templated YAML (Helm and the like: a line starting with `{{`) is not YAML until rendered: not checked, and says so.
Settings: python (overrides the plugins' environment Python).
"""

import json
import re
from pathlib import Path

from editor.plugin_api import Problem, Section

LANGUAGES = {'yaml'}
HELPER = Path(__file__).resolve().parent / 'helpers' / 'yaml_check.py'
CONFIGS = ('.yamllint', '.yamllint.yaml', '.yamllint.yml')
TEMPLATE = re.compile(r'^\s*\{\{', re.MULTILINE)


def _python(api):
    return api.helper_python()


def check(api):
    return None if api.ensure_helper_env() else 'no plugins Python yet: preparing plugins/.venv with uv sync (or set python in [plugins.yaml_lint])'


def _config(file):
    top = Path(str(file.absolute)[: -len(file.path)].rstrip('/'))
    folder = file.absolute.parent
    while True:
        for name in CONFIGS:
            if (folder / name).is_file():
                return folder / name
        if folder == top or folder.parent == folder:
            return None
        folder = folder.parent


def _check(api, file, text):
    config = _config(file)
    result = api.run([_python(api), '-I', str(HELPER), file.path, str(config or '')], input=text, timeout=20)
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip()[-300:] or 'yaml_check failed')
    return json.loads(result.stdout), config


def problems(api, file, text):
    if TEMPLATE.search(text):
        return []
    found, _ = _check(api, file, text)
    return [
        Problem(line=p['line'], column=p['column'], message=f"{p['rule'] or 'syntax'}: {p['message']}",
                severity='error' if p['level'] == 'error' and not p['rule'] else 'warning')
        for p in found['problems']
    ]


def on_file_changed(event, api):
    api.report(event.file, problems(api, event.file, event.data['text']))


def on_file_read(event, api):
    api.report(event.file, problems(api, event.file, api.read(event.file)))


def file_info(file, api):
    text = api.read(file)
    if TEMPLATE.search(text):
        return Section('YAML', [('Syntax', 'templated (a line starts with {{): not checked until rendered')])
    found, config = _check(api, file, text)
    top = Path(str(file.absolute)[: -len(file.path)].rstrip('/'))
    rows = [
        ('Syntax', f"error: {found['error']}" if found['error'] else 'parses'),
        ('Documents', str(found['documents'])),
        ('yamllint', f"{found['yamllint']} with {config.relative_to(top) if config else 'the relaxed preset'}"),
        ('Problems', f"{sum(p['level'] == 'error' for p in found['problems'])} errors, {sum(p['level'] == 'warning' for p in found['problems'])} warnings"),
    ]
    for index, document in enumerate(found['top']):
        label = 'Top level' if len(found['top']) == 1 else f'Document {index + 1}'
        rows.append((label, f"{document['kind']}" + (f": {', '.join(document['keys'])}" if document['keys'] else '')))
    if 'jobs' in sum((d['keys'] for d in found['top']), []) and ('on' in sum((d['keys'] for d in found['top']), []) or 'True' in sum((d['keys'] for d in found['top']), [])):
        rows.append(('Looks like', 'a GitHub Actions workflow'))
    return Section('YAML', rows)
