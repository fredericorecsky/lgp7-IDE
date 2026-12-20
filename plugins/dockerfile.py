"""Dockerfile: syntax and common mistakes, from the editor's own reading of the file, and in the Info view what
Docker on this machine has of it.

Errors: an unknown instruction, no FROM before the first instruction (ARG aside), a FROM without an image, a JSON
form ([...]) that is not a JSON list of strings, a line continuation at the end of the file. Warnings: an image
without a tag or on :latest, COPY --from of a stage not defined earlier, a stage name used twice, MAINTAINER
(deprecated), ENV in the old `ENV KEY value` form. Heredocs (RUN <<EOF) and parser directives are understood.
The Info view lists stages, base images, ports, ARG and ENV names (never values), USER, WORKDIR, ENTRYPOINT, CMD,
then Docker's state, asked read-only (buildx history ls/inspect, image ls/inspect, ps; never build, run, pull or
stop): the recent builds of this file, the images they made (Compose builds label theirs with the project), the
containers on those images, and which base images are here.
Settings: binary (default "docker"), docker_state (default true: false leaves Docker out), builds_checked (20).
"""

import json
import re
from datetime import datetime

from editor.plugin_api import Problem, Section, Verdict

LANGUAGES = {'dockerfile'}
INSTRUCTIONS = {
    'FROM', 'RUN', 'CMD', 'LABEL', 'MAINTAINER', 'EXPOSE', 'ENV', 'ADD', 'COPY', 'ENTRYPOINT', 'VOLUME', 'USER',
    'WORKDIR', 'ARG', 'ONBUILD', 'STOPSIGNAL', 'HEALTHCHECK', 'SHELL',
}
JSON_FORM = {'RUN', 'CMD', 'ENTRYPOINT', 'SHELL', 'VOLUME'}
DIRECTIVE = re.compile(r'^#\s*(syntax|escape|check)\s*=\s*(\S+)', re.IGNORECASE)
HEREDOC = re.compile(r'<<-?\s*["\']?(\w+)["\']?')


def _instructions(text):
    """[(line, KEYWORD, arguments)] with continuations joined and heredoc bodies skipped; plus directives and an
    unfinished continuation's line."""
    lines = text.splitlines()
    escape = '\\'
    directives = {}
    for line in lines:
        found = DIRECTIVE.match(line)
        if not found:
            break
        directives[found.group(1).lower()] = found.group(2)
    escape = directives.get('escape', escape)
    found, index, dangling = [], 0, None
    while index < len(lines):
        start, line = index + 1, lines[index]
        index += 1
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        parts = [line]
        while parts[-1].rstrip().endswith(escape):
            parts[-1] = parts[-1].rstrip()[:-1]
            while index < len(lines) and lines[index].lstrip().startswith('#'):
                index += 1
            if index >= len(lines):
                dangling = start
                break
            parts.append(lines[index])
            index += 1
        joined = ' '.join(part.strip() for part in parts)
        keyword, _, arguments = joined.partition(' ')
        for marker in HEREDOC.findall(arguments) if keyword.upper() in ('RUN', 'COPY', 'ADD') else []:
            while index < len(lines) and lines[index].strip() != marker:
                index += 1
            index += 1
        found.append((start, keyword, arguments.strip()))
    return found, directives, dangling


def problems(text):
    found, _, dangling = _instructions(text)
    result, stages, seen_from = [], [], False
    for line, keyword, arguments in found:
        upper = keyword.upper()
        if upper not in INSTRUCTIONS:
            result.append(Problem(line=line, message=f'unknown instruction {keyword}'))
            continue
        if not seen_from and upper not in ('FROM', 'ARG'):
            result.append(Problem(line=line, message=f'{upper} before the first FROM'))
        if upper == 'FROM':
            seen_from = True
            words = [word for word in arguments.split() if not word.startswith('--')]
            if not words:
                result.append(Problem(line=line, message='FROM without an image'))
                continue
            image = words[0]
            if image.lower() != 'scratch' and image not in stages and '$' not in image and '@' not in image:
                tag = image.rsplit('/', 1)[-1].partition(':')[2]
                if not tag or tag == 'latest':
                    result.append(Problem(line=line, message=f'{image}: pin a tag (not latest) for repeatable builds', severity='warning'))
            if len(words) >= 3 and words[1].lower() == 'as':
                if words[2] in stages:
                    result.append(Problem(line=line, message=f'stage name {words[2]} used twice', severity='warning'))
                stages.append(words[2])
        if upper in JSON_FORM and arguments.startswith('['):
            try:
                parsed = json.loads(arguments)
                valid = isinstance(parsed, list) and all(isinstance(item, str) for item in parsed)
            except ValueError:
                valid = False
            if not valid:
                result.append(Problem(line=line, message=f'{upper}: [...] must be a JSON list of strings (double quotes)'))
        if upper == 'COPY':
            source = re.search(r'--from=(\S+)', arguments)
            if source and not source.group(1).isdigit() and source.group(1) not in stages and ':' not in source.group(1) and '/' not in source.group(1):
                result.append(Problem(line=line, message=f'COPY --from={source.group(1)}: no stage of that name before here', severity='warning'))
        if upper == 'MAINTAINER':
            result.append(Problem(line=line, message='MAINTAINER is deprecated: use LABEL', severity='warning'))
        if upper == 'ENV' and arguments and '=' not in arguments.split()[0]:
            result.append(Problem(line=line, message='ENV KEY value is the old form: use ENV KEY=value', severity='warning'))
    if not seen_from and found:
        result.append(Problem(line=found[0][0], message='no FROM'))
    if dangling:
        result.append(Problem(line=dangling, message='line continuation at the end of the file'))
    return result


def before_save(file, text, api):
    return Verdict(problems=problems(text))


def on_file_changed(event, api):
    api.report(event.file, problems(event.data['text']))


def file_info(file, api):
    text = api.read(file)
    found, directives, _ = _instructions(text)
    stages, ports, args, envs, users, workdirs, entry, command, health = [], [], [], [], [], [], None, None, 'no'
    for _, keyword, arguments in found:
        upper = keyword.upper()
        if upper == 'FROM':
            words = [word for word in arguments.split() if not word.startswith('--')]
            name = words[2] if len(words) >= 3 and words[1].lower() == 'as' else f'#{len(stages)}'
            stages.append(f'{name} ← {words[0] if words else "?"}')
        elif upper == 'EXPOSE':
            ports += arguments.split()
        elif upper == 'ARG':
            args.append(arguments.split('=')[0])
        elif upper == 'ENV':
            envs += [pair.split('=')[0] for pair in arguments.split()] if '=' in arguments.split()[0] else [arguments.split()[0]]
        elif upper == 'USER':
            users.append(arguments)
        elif upper == 'WORKDIR':
            workdirs.append(arguments)
        elif upper == 'ENTRYPOINT':
            entry = arguments
        elif upper == 'CMD':
            command = arguments
        elif upper == 'HEALTHCHECK':
            health = 'none (disabled)' if arguments.upper().startswith('NONE') else 'yes'
    errors = [problem for problem in problems(text) if problem.severity == 'error']
    rows = [
        ('Syntax', f'line {errors[0].line}: {errors[0].message}' if errors else 'reads'),
        ('Stages', ' · '.join(stages) or 'none'),
        ('Exposed ports', ', '.join(ports) or 'none'),
        ('ARG names', ', '.join(args) or 'none'),
        ('ENV names', ', '.join(envs) or 'none'),
        ('Runs as', users[-1] if users else 'root (no USER)'),
        ('Working directory', workdirs[-1] if workdirs else '/ (no WORKDIR)'),
        ('ENTRYPOINT', entry or 'none'),
        ('CMD', command or 'none'),
        ('HEALTHCHECK', health),
    ]
    if directives:
        rows.insert(1, ('Directives', ', '.join(f'{key}={value}' for key, value in directives.items())))
    sections = [Section('Dockerfile', rows)]
    if api.settings.get('docker_state', True):
        bases = [stage.split(' ← ', 1)[1] for stage in stages if '$' not in stage]
        names = {stage.split(' ← ', 1)[0] for stage in stages}
        sections.append(_docker_state(file, api, [base for base in bases if base not in names]))
    return sections


# Docker on this machine, read-only

def _docker(api, *args, timeout=10):
    docker = api.which(api.settings.get('binary', 'docker'))
    result = api.run([docker, *args], timeout=timeout, env={'DOCKER_CLI_HINTS': 'false'})
    return result.returncode == 0, result.stdout


def _json_lines(text):
    text = text.strip()
    if text.startswith('['):
        return json.loads(text)
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def _builds(api, path):
    """The recent builds of this Dockerfile, newest first, from BuildKit's history (its path is the repository's)."""
    ok, out = _docker(api, 'buildx', 'history', 'ls', '--format', 'json')
    if not ok:
        return []
    found = []
    for record in _json_lines(out)[: api.settings.get('builds_checked', 20)]:
        ok, detail = _docker(api, 'buildx', 'history', 'inspect', record['ref'].rsplit('/', 1)[-1], '--format', 'json')
        if not ok:
            continue
        detail = json.loads(detail)
        dockerfile = detail.get('Dockerfile') or ''
        if dockerfile and (path == dockerfile or path.endswith('/' + dockerfile) or dockerfile.endswith('/' + path)):
            found.append(detail)
    return found


def _when(stamp):
    try:
        return datetime.fromisoformat(stamp.replace('Z', '+00:00')).astimezone().strftime('%Y-%m-%d %H:%M')
    except (ValueError, AttributeError):
        return stamp or '?'


def _docker_state(file, api, bases):
    if not api.which(api.settings.get('binary', 'docker')):
        return Section('Docker on this machine', [('Docker', 'not found')])
    ok, version = _docker(api, 'version', '--format', '{{.Server.Version}}', timeout=5)
    if not ok:
        return Section('Docker on this machine', [('Docker', 'not running')])
    rows = [('Docker', version.strip())]
    builds = _builds(api, file.path)
    if builds:
        last = builds[0]
        steps = f"{last.get('NumCachedSteps', 0)} of {last.get('NumTotalSteps', 0)} steps cached"
        rows.append(('Builds of this file', f'{len(builds)} recent; last {_when(last.get("CompletedAt") or last.get("StartedAt"))}, {last.get("Status")}, {steps}'))
    else:
        rows.append(('Builds of this file', 'none in the recent build history'))
    images = []
    for project in sorted({build.get('Name') for build in builds if build.get('Name')}):
        ok, out = _docker(api, 'image', 'ls', '--filter', f'label=com.docker.compose.project={project}', '--format', 'json')
        images += _json_lines(out) if ok else []
    for image in images:
        rows.append((f"Image {image['Repository']}:{image['Tag']}", f"{image['ID']}, {image['CreatedSince']}, {image['Size']}"))
    names = {f"{image['Repository']}:{image['Tag']}" for image in images} | {image['Repository'] for image in images}
    if names:
        ok, out = _docker(api, 'ps', '--all', '--format', 'json')
        for container in _json_lines(out) if ok else []:
            if container.get('Image') in names:
                rows.append((f"Container {container['Names']}", f"{container['State']}: {container['Status']}"))
    for base in bases:
        ok, out = _docker(api, 'image', 'inspect', base, '--format', '{{.Id}} {{.Created}} {{.Size}}')
        if ok:
            image_id, created, size = out.split()
            rows.append((f'Base {base}', f'here: {image_id[7:19]}, created {created[:10]}, {int(size) / 1e6:.0f} MB'))
        else:
            rows.append((f'Base {base}', 'not pulled on this machine'))
    return Section('Docker on this machine', rows)
