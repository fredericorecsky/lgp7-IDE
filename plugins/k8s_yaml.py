"""Kubernetes manifests: `kubectl apply --dry-run=client --validate=false -f -` on the text, while typing and on
open. What kubectl says becomes warnings (never refusing a save: the cluster's schema may differ from what is
checked). A client dry-run still needs a reachable cluster for discovery; without one, nothing is reported and the
Info view says so. Templated YAML (a line starting with {{, e.g. Helm) and files inside a Helm chart are skipped.
The Info view lists the resources (apiVersion, kind, name) found in the documents.
Files: *.yaml, *.yml that are not templated (language yaml).
Settings: kubectl (name or path, default "kubectl")."""

import re
from pathlib import Path

from editor.plugin_api import Problem, Section

LANGUAGES = {'yaml'}
TEMPLATE = re.compile(r'^\s*\{\{', re.MULTILINE)
CHART_FILE = 'Chart.yaml'
KIND = re.compile(r'^kind:\s*(\S+)', re.MULTILINE)
APIVERSION = re.compile(r'^apiVersion:\s*(\S+)', re.MULTILINE)
NAME = re.compile(r'^\s{2}name:\s*(\S+)', re.MULTILINE)
ERROR = re.compile(r'^error:\s*(.*)$', re.IGNORECASE | re.MULTILINE)
NO_CLUSTER = re.compile(r'connection refused|no such host|dial tcp|unable to recognize|the server could not', re.IGNORECASE)


def _kubectl(api):
    return api.which(str(api.settings.get('kubectl', 'kubectl')))


def check(api):
    return None if _kubectl(api) else 'no kubectl in PATH: install kubectl, or set kubectl in [plugins.k8s_yaml]'


def _templated_or_chart(file, text):
    if TEMPLATE.search(text):
        return True
    folder = file.absolute.parent
    top = Path(str(file.absolute)[: -len(file.path)].rstrip('/'))
    while folder != top and folder.parent != folder:
        if (folder / CHART_FILE).is_file():
            return True
        folder = folder.parent
    return (folder / CHART_FILE).is_file()


def problems(api, file, text):
    if _templated_or_chart(file, text):
        return []
    result = api.run([_kubectl(api), 'apply', '--dry-run=client', '--validate=false', '-f', '-'], input=text, timeout=60)
    output = result.stderr + result.stdout
    if NO_CLUSTER.search(output) or (result.returncode == 0 and not ERROR.search(output)):
        return []
    messages = ERROR.findall(output) or [line.strip() for line in output.splitlines() if line.strip().lower().startswith('error')]
    return [Problem(line=1, message=message.strip()[:300], severity='warning') for message in messages][:20]


def on_file_changed(event, api):
    api.report(event.file, problems(api, event.file, event.data['text']))


def on_file_read(event, api):
    api.report(event.file, problems(api, event.file, api.read(event.file)))


def file_info(file, api):
    text = api.read(file)
    if _templated_or_chart(file, text):
        return Section('Kubernetes', [('Checked', 'no: templated or inside a Helm chart')])
    result = api.run([_kubectl(api), 'apply', '--dry-run=client', '--validate=false', '-f', '-'], input=text, timeout=60)
    checked = 'no: no cluster reachable (client dry-run needs one for discovery)' if NO_CLUSTER.search(result.stderr + result.stdout) else 'yes (client dry-run)'
    kinds = KIND.findall(text)
    versions = APIVERSION.findall(text)
    names = NAME.findall(text)
    resources = [f'{v} {k}' + (f' {n}' if n else '') for v, k, n in zip(versions, kinds, names)] or ['—']
    rows = [
        ('Checked', checked),
        ('Resources', f'{len(kinds)}' + (f": {', '.join(resources[:10])}" if kinds else '')),
    ]
    return Section('Kubernetes', rows)
