"""Dependencies: for requirements files and pyproject.toml, in the Info view, each package's latest version and the
known vulnerabilities of the pinned one, from PyPI's public JSON API (its vulnerabilities come from the PyPA
advisory database).

Files: requirements*.txt, constraints*.txt, *.in, pyproject.toml ([project] dependencies and optional ones,
[dependency-groups], [tool.poetry] dependencies). `-r`/`-c` includes are followed inside the worktree. Exact pins
(==) are checked for vulnerabilities; a range shows itself and the latest version. VCS, URL and editable lines are
listed as not checked.

Outbound: only GET https://pypi.org/pypi/<name>/json and /pypi/<name>/<version>/json, package names and versions
only, in parallel, answers cached in memory. Only when the Info view opens; never while typing or on save.
Settings: skip (package names never asked about), cache_hours (6), workers (8).
"""

import json
import re
import threading
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from editor.plugin_api import Section

EXTENSIONS = {'txt', 'in', 'toml'}
TIMEOUT_SEC = 90
FILE = re.compile(r'^(requirements|constraints)[\w.-]*\.(txt|in)$|^[\w.-]+\.in$|^pyproject\.toml$')
REQUIREMENT = re.compile(
    r'^\s*([A-Za-z0-9][A-Za-z0-9._-]*)\s*(\[[^\]]*\])?\s*((?:===|==|>=|<=|~=|!=|>|<)\s*[^;,\s]+(?:\s*,\s*(?:===|==|>=|<=|~=|!=|>|<)\s*[^;,\s]+)*)?'
)
PYPI = 'https://pypi.org/pypi'
_cache: dict[str, tuple[float, object]] = {}
_lock = threading.Lock()


def _normal(name):
    return re.sub(r'[-_.]+', '-', name).lower()


# Reading the files

def _requirements_txt(path, top, seen):
    """[(name, spec, origin)] of a requirements file, includes followed; origin names the file and line."""
    found = []
    path = path.resolve()
    if path in seen or len(seen) > 20:
        return found
    seen.add(path)
    text = path.read_text(encoding='utf-8', errors='replace').replace('\\\n', ' ')
    for number, raw in enumerate(text.splitlines(), 1):
        line = re.sub(r'(^|\s)#.*$', '', raw).strip()
        origin = f'{path.relative_to(top)}:{number}'
        include = re.match(r'^(?:-r|-c|--requirement|--constraint)\s*=?\s*(\S+)', line)
        if include:
            target = (path.parent / include.group(1)).resolve()
            if target.is_file() and top in target.parents:
                found += _requirements_txt(target, top, seen)
            continue
        if not line or line.startswith('-') and not line.startswith('-e'):
            continue
        if line.startswith('-e') or '://' in line or line.startswith(('git+', '.', '/')):
            found.append((line.split('#egg=')[-1] if '#egg=' in line else line[:60], 'not checked (URL, VCS or path)', origin))
            continue
        requirement = REQUIREMENT.match(line.split('--hash')[0])
        if requirement:
            found.append((requirement.group(1), (requirement.group(3) or '').replace(' ', ''), origin))
    return found


def _pyproject(path, top):
    data = tomllib.loads(path.read_text(encoding='utf-8'))
    strings = []
    project = data.get('project', {})
    strings += [(item, 'project') for item in project.get('dependencies', [])]
    for group, items in project.get('optional-dependencies', {}).items():
        strings += [(item, f'optional {group}') for item in items]
    for group, items in data.get('dependency-groups', {}).items():
        strings += [(item, f'group {group}') for item in items if isinstance(item, str)]
    found = []
    for item, origin in strings:
        requirement = REQUIREMENT.match(item)
        if requirement:
            found.append((requirement.group(1), (requirement.group(3) or '').replace(' ', ''), f'{path.name} ({origin})'))
    for name, value in data.get('tool', {}).get('poetry', {}).get('dependencies', {}).items():
        if name.lower() == 'python':
            continue
        spec = value if isinstance(value, str) else value.get('version', '') if isinstance(value, dict) else ''
        found.append((name, f'=={spec}' if re.fullmatch(r'[\d.]+', spec or '') else spec, f'{path.name} (poetry)'))
    return found


# Asking PyPI

def _get(url, cache_seconds):
    with _lock:
        cached = _cache.get(url)
        if cached and time.time() - cached[0] < cache_seconds:
            return cached[1]
    request = urllib.request.Request(url, headers={'Accept': 'application/json', 'User-Agent': 'editor-dependencies-plugin'})
    try:
        with urllib.request.urlopen(request, timeout=15) as answer:  # noqa: S310 - a fixed https URL
            data = json.load(answer)
    except urllib.error.HTTPError as error:
        data = {'error': f'PyPI answered {error.code}'}
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as error:
        return {'error': f'PyPI not reached: {getattr(error, "reason", error)}'}
    with _lock:
        _cache[url] = (time.time(), data)
    return data


def _age(stamp):
    try:
        released = datetime.fromisoformat(stamp.replace('Z', '+00:00'))
    except (ValueError, AttributeError):
        return ''
    days = (datetime.now(timezone.utc) - released.astimezone(timezone.utc)).days
    return f'{days} days old' if days != 1 else '1 day old'


def _look_up(name, spec, cache_seconds):
    """What PyPI says of one requirement: latest, its age, and the pinned version's vulnerabilities."""
    quoted = urllib.parse.quote(_normal(name))
    package = _get(f'{PYPI}/{quoted}/json', cache_seconds)
    if 'error' in package:
        return {'error': package['error']}
    latest = package['info']['version']
    files = package.get('releases', {}).get(latest) or []
    result = {'latest': latest, 'age': _age(files[0]['upload_time_iso_8601']) if files else '', 'vulnerabilities': None}
    pinned = re.fullmatch(r'===?([^,]+)', spec or '')
    if pinned:
        release = _get(f'{PYPI}/{quoted}/{urllib.parse.quote(pinned.group(1))}/json', cache_seconds)
        if 'error' in release:
            result['error'] = release['error']
        else:
            result['vulnerabilities'] = [item for item in release.get('vulnerabilities') or [] if not item.get('withdrawn')]
    return result


def _summary(issue):
    """The advisory's first line of prose: its summary, else the first line of its details that is not a heading."""
    for text in (issue.get('summary'), issue.get('details')):
        for line in (text or '').splitlines():
            line = line.strip()
            if line and not line.startswith('#'):
                return line[:160]
    return ''


def _merged(issues):
    """One line per vulnerability: advisories sharing a CVE (a PYSEC and a GHSA, say) become one."""
    groups = []
    for issue in issues:
        keys = {issue['id'], *(issue.get('aliases') or [])}
        group = next((group for group in groups if group['keys'] & keys), None)
        if group is None:
            groups.append({'keys': keys, 'issues': [issue]})
        else:
            group['keys'] |= keys
            group['issues'].append(issue)
    lines = []
    for group in groups:
        ids = sorted(key for key in group['keys'] if not key.startswith('CVE'))
        cves = sorted(key for key in group['keys'] if key.startswith('CVE'))
        fixed = sorted({version for issue in group['issues'] for version in issue.get('fixed_in') or []})
        summary = next((found for found in map(_summary, group['issues']) if found), '')
        lines.append(f"{', '.join(cves) or ids[0]} ({', '.join(ids)}): fixed in {', '.join(fixed) or 'no fix listed'}. {summary}".strip())
    return lines


def file_info(file, api):
    name = file.path.rsplit('/', 1)[-1]
    if not FILE.match(name):
        return None
    top = Path(str(file.absolute)[: -len(file.path)].rstrip('/')).resolve()
    try:
        found = _pyproject(file.absolute.resolve(), top) if name == 'pyproject.toml' else _requirements_txt(file.absolute, top, set())
    except (tomllib.TOMLDecodeError, OSError) as error:
        return Section('Dependencies', [('Read', f'could not read it: {error}')])
    if not found:
        return Section('Dependencies', [('Packages', 'none')])
    skip = {_normal(item) for item in api.settings.get('skip', [])}
    cache_seconds = api.settings.get('cache_hours', 6) * 3600
    asked = [(n, s, o) for n, s, o in found if not s.startswith('not checked') and _normal(n) not in skip]
    with ThreadPoolExecutor(max_workers=api.settings.get('workers', 8)) as pool:
        answers = dict(zip([(n, s) for n, s, _ in asked], pool.map(lambda item: _look_up(item[0], item[1], cache_seconds), asked)))
    vulnerable, behind, failed, rows, findings = 0, 0, 0, [], []
    for package, spec, origin in found:
        answer = answers.get((package, spec))
        if answer is None:
            rows.append((package, f"{spec or 'any version'} · not asked ({'skipped' if _normal(package) in skip else 'not on PyPI'}) · {origin}"))
            continue
        if 'error' in answer and 'latest' not in answer:
            failed += 1
            rows.append((package, f"{spec or 'any version'} · {answer['error']} · {origin}"))
            continue
        pinned = re.fullmatch(r'===?([^,]+)', spec or '')
        is_behind = pinned and pinned.group(1) != answer['latest']
        behind += bool(is_behind)
        parts = [spec or 'any version', f"latest {answer['latest']}" + (f" ({answer['age']})" if answer['age'] else '') + (' · behind' if is_behind else '')]
        issues = answer.get('vulnerabilities') or []
        if issues:
            vulnerable += 1
            count = len(_merged(issues))
            parts.append(f'{count} vulnerabilit' + ('y' if count == 1 else 'ies'))
            for advisory in _merged(issues):
                findings.append((f"{package} {pinned.group(1)}", advisory))
        rows.append((package, ' · '.join(parts) + f' · {origin}'))
    summary = [
        ('Packages', f'{len(found)} ({sum(bool(re.fullmatch(r"===?[^,]+", s or "")) for _, s, _ in found)} pinned exactly)'),
        ('Vulnerable', f'{vulnerable} package(s), {len(findings)} vulnerabilities' if vulnerable else 'none known'),
        ('Behind the latest', str(behind)),
        ('Source', 'PyPI JSON API (vulnerabilities: PyPA advisory database), cached ' + f"{api.settings.get('cache_hours', 6)} h"),
    ]
    if failed:
        summary.append(('Not answered', str(failed)))
    sections = [Section('Dependencies', summary)]
    if findings:
        sections.append(Section('Vulnerabilities', findings))
    sections.append(Section('Packages', rows))
    return sections
