"""Docker Compose: whether a compose file is valid, and what it defines, through `docker compose config`.

The one command run is `docker compose ... config --no-interpolate`: it reads the file (the unsaved text on stdin)
and the files it names, checks them against the Compose schema, and starts, builds, pulls or contacts nothing.
Values are never shown: Compose may merge env_file contents into its answer, so environments are not read from it.
Problems are warnings and an unreadable YAML is an error, shown while typing and after a save; a save is never
refused (an env_file missing on this machine is not the file's fault).
The Info view also says whether the project runs: `docker compose ps --all` (read-only), each container's
service, state, status and ports.
Settings: binary (default "docker"), docker_state (default true: false leaves the running state out).
"""

import json
import re

from editor.plugin_api import Problem, Section

LANGUAGES = {'yaml'}
NAME = re.compile(r'^(docker-)?compose(\.[\w-]+)?\.ya?ml$')
QUIET = {'DOCKER_CLI_HINTS': 'false', 'COMPOSE_STATUS_STDOUT': '0'}


def _is_compose(file):
    return bool(NAME.match(file.path.rsplit('/', 1)[-1]))


def _docker(api):
    return api.which(api.settings.get('binary', 'docker'))


def _config(api, file, text=None, as_json=False):
    """(ok, stdout, stderr) of `docker compose config` on the file, or on text in its place."""
    folder = file.absolute.parent
    source = ['-f', '-'] if text is not None else ['-f', str(file.absolute)]
    shape = ['--format', 'json'] if as_json else ['--quiet']
    argv = [_docker(api), 'compose', '--project-directory', str(folder), *source, 'config', '--no-interpolate', *shape]
    result = api.run(argv, cwd=folder, input=text, timeout=15, env=QUIET)
    return result.returncode == 0, result.stdout, result.stderr


def _problems(api, file, text):
    if not _docker(api):
        return []
    ok, _, stderr = _config(api, file, text)
    if ok:
        return []
    message = stderr.strip().splitlines()[-1] if stderr.strip() else 'docker compose config failed'
    message = re.sub(r'^validating [^:]+: ', '', message)
    line = re.search(r'line (\d+)', message)
    if line:
        return [Problem(line=int(line.group(1)), message=message)]
    # A schema error names the key (services.web.portz): point at its first line in the text.
    key = re.match(r'([\w.-]+) ', message)
    last = key.group(1).split('.')[-1] if key else ''
    at = next((index for index, row in enumerate(text.splitlines(), 1) if last and re.match(rf'\s*{re.escape(last)}\s*:', row)), 1)
    return [Problem(line=at, message=message, severity='warning')]


def on_file_changed(event, api):
    if _is_compose(event.file):
        api.report(event.file, _problems(api, event.file, event.data['text']))


def on_file_saved(event, api):
    if _is_compose(event.file):
        api.report(event.file, _problems(api, event.file, api.read(event.file)))


def file_info(file, api):
    if not _is_compose(file):
        return None
    if not _docker(api):
        return Section('Compose', [('Checked', 'no: docker not found')])
    ok, out, err = _config(api, file, as_json=True)
    if not ok:
        return Section('Compose', [('Valid', 'no'), ('Problem', re.sub(r'^validating [^:]+: ', '', err.strip().splitlines()[-1] if err.strip() else '?'))])
    config = json.loads(out)
    rows = [('Valid', 'yes'), ('Project', config.get('name', '?'))]
    services = config.get('services', {})
    for name, service in sorted(services.items()):
        build = service.get('build')
        source = service.get('image') or (f"build {build.get('context', '.')}" if isinstance(build, dict) else 'build')
        ports = [f"{p.get('published', '')}:{p.get('target', '')}".lstrip(':') if isinstance(p, dict) else str(p) for p in service.get('ports', [])]
        details = [source]
        if ports:
            details.append(f"ports {', '.join(ports)}")
        if service.get('depends_on'):
            details.append(f"after {', '.join(service['depends_on'])}")
        if service.get('profiles'):
            details.append(f"profiles {', '.join(service['profiles'])}")
        if service.get('volumes'):
            details.append(f"{len(service['volumes'])} volume(s)")
        rows.append((f'Service {name}', ' · '.join(details)))
    for kind in ('networks', 'volumes', 'secrets', 'configs'):
        names = sorted(config.get(kind) or {})
        if names:
            rows.append((kind.capitalize(), ', '.join(names)))
    sections = [Section('Compose', rows)]
    if api.settings.get('docker_state', True):
        sections.append(_running(api, file, sorted(services)))
    return sections


def _running(api, file, services):
    """The project's containers on this machine, read-only (docker compose ps --all)."""
    folder = file.absolute.parent
    argv = [_docker(api), 'compose', '--project-directory', str(folder), '-f', str(file.absolute), 'ps', '--all', '--format', 'json']
    result = api.run(argv, cwd=folder, timeout=10, env=QUIET)
    if result.returncode != 0:
        reason = 'Docker not running' if 'daemon' in result.stderr.lower() else (result.stderr.strip().splitlines() or ['?'])[-1]
        return Section('Running on this machine', [('State', reason)])
    text = result.stdout.strip()
    containers = json.loads(text) if text.startswith('[') else [json.loads(line) for line in text.splitlines() if line.strip()]
    running = sorted({container['Service'] for container in containers if container.get('State') == 'running'})
    rows = [('Project', f'running: {len(running)} of {len(services)} services' if containers else 'not running: no containers')]
    for container in containers:
        ports = ', '.join(sorted({f"{p['PublishedPort']}:{p['TargetPort']}" for p in container.get('Publishers') or [] if p.get('PublishedPort')}))
        rows.append((f"{container['Service']} ({container['Name']})", f"{container['State']}: {container['Status']}" + (f' · ports {ports}' if ports else '')))
    return Section('Running on this machine', rows)
