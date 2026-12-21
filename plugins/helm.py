"""Helm charts: a chart is a folder with a Chart.yaml. For the Chart.yaml itself, `helm lint` on the chart (its
[ERROR] lines become problems, errors — a save is refused); for a template under templates/, `helm template` on
just that template (-s), and parse errors mapped back to the file's lines (`parse error at (chart/path:line)`).
The Info view: for Chart.yaml, its name, apiVersion and version, and the templates found; for a template, the
chart it belongs to. Templated YAML is exactly what helm checks, so — unlike yaml_lint — it is not skipped.
Files: *.yaml, *.yml inside a chart (language yaml).
Settings: helm (name or path, default "helm")."""

import re
from pathlib import Path

from editor.plugin_api import Problem, Section

LANGUAGES = {'yaml'}
CHART_FILE = 'Chart.yaml'
ERROR_LINE = re.compile(r'^\[ERROR\]\s*([^:]+):\s*(.*)$', re.IGNORECASE)
PARSE_AT = re.compile(r'\((?P<path>[^():]+):(?P<line>\d+)\)')
CALLING = re.compile(r'template:\s*"?([^":]+):(?P<line>\d+)')
KEY = re.compile(r'^(\w+):\s*(.+)$', re.MULTILINE)


def _helm(api):
    return api.which(str(api.settings.get('helm', 'helm')))


def check(api):
    return None if _helm(api) else 'no helm in PATH: install Helm, or set helm in [plugins.helm]'


def _top(file):
    return Path(str(file.absolute)[: -len(file.path)].rstrip('/'))


def _chart_of(file):
    """The chart folder above the file (the nearest folder with a Chart.yaml, up to the worktree's top)."""
    top = _top(file)
    folder = file.absolute.parent
    while True:
        if (folder / CHART_FILE).is_file():
            return folder
        if folder == top or folder.parent == folder:
            return None
        folder = folder.parent


def _is_chart_file(file):
    chart = _chart_of(file)
    if chart is None:
        return None
    if file.absolute.name == CHART_FILE:
        return chart, ''
    relative = file.absolute.relative_to(chart).as_posix()
    if relative.startswith('templates/'):
        return chart, relative
    return chart, None  # a chart's other yaml (values.yaml): no problems of its own


def problems(api, file, text):
    found = _is_chart_file(file)
    if not found:
        return []
    chart, template = found
    if template:
        result = api.run([_helm(api), 'template', str(chart), '-s', template], cwd=chart, timeout=60)
    else:
        result = api.run([_helm(api), 'lint', str(chart)], cwd=chart, timeout=60)
    if result.returncode == 0 and not result.stderr.strip():
        return []
    found_problems = []
    output = result.stdout + '\n' + result.stderr
    is_chart_file = file.absolute.name == CHART_FILE
    for line in output.splitlines():
        line = line.strip()
        if not line or re.search(r'\d+ chart\(s\) linted', line, re.IGNORECASE):
            continue  # lint's summary line, not an error
        found = ERROR_LINE.match(line)
        if found:
            where = found.group(1)
            # a lint error names the file it is about: ours, or — for the Chart.yaml — any file of the chart
            about_ours = where.endswith(file.path)
            if about_ours or (is_chart_file and where != CHART_FILE):
                message = found.group(2).strip() or line
                if not about_ours:
                    message = f'{where}: {message}'
                found_problems.append(Problem(line=1, message=message[:300]))
            continue
        found = PARSE_AT.search(line) or CALLING.search(line)
        if found and found.group('path').endswith(file.path):
            found_problems.append(Problem(line=int(found.group('line')), message=line[:300]))
        elif line.startswith('Error:') and not found:
            found_problems.append(Problem(line=1, message=line[:300]))
    return found_problems


def on_file_changed(event, api):
    api.report(event.file, problems(api, event.file, event.data['text']))


def on_file_read(event, api):
    api.report(event.file, problems(api, event.file, api.read(event.file)))


def file_info(file, api):
    chart = _chart_of(file)
    if chart is None:
        return None
    if file.absolute.name == CHART_FILE:
        keys = dict(KEY.findall(api.read(file)))
        templates = sorted(p.relative_to(chart).as_posix() for p in chart.glob('templates/*') if p.is_file())
        rows = [
            ('Chart', f"{keys.get('name', '?')} {keys.get('version', '')} ({keys.get('apiVersion', '?')})"),
            ('Folder', chart.relative_to(_top(file)).as_posix() or '.'),
            ('Templates', f'{len(templates)}' + (f": {', '.join(templates[:8])}" if templates else '')),
            ('helm lint', 'passes' if not problems(api, file, api.read(file)) else 'has errors (see Problems)'),
        ]
        return Section('Helm chart', rows)
    relative = file.absolute.relative_to(chart).as_posix()
    return Section('Helm template', [
        ('Chart', chart.relative_to(_top(file)).as_posix() or '.'),
        ('Template', relative),
        ('Render', 'parses' if not problems(api, file, api.read(file)) else 'has errors (see Problems)'),
    ])
