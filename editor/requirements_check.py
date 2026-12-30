"""What the editor and its plugins need, and whether this machine has it: `./lgp7 check`.

Runs with the system's python3 and the standard library only, so it works before `uv sync` made .venv. Reads files
and asks programs their version; installs, starts and changes nothing. Docker's daemon and gh's login are asked
read-only. Exit status 1 when something the editor itself needs is missing; plugins' needs only report.

python -m editor.requirements_check --venv PATH --plugins-venv PATH
"""

import argparse
import json
import shutil
import socket
import subprocess
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
MIN_PYTHON = (3, 11)
# Each shipped plugin: what it needs beyond the editor, as (kind, name). kind: tool (a program on PATH),
# venv (a package in the plugins' venv), daemon (docker running), login (gh logged in), network.
NEEDS = {
    'python_syntax': [], 'json_files': [], 'xml_files': [], 'csv_files': [], 'makefile': [], 'web': [],
    'images': [], 'archives': [], 'numpy_files': [], 'parquet': [], 'terraform_plan': [], 'android': [],
    'pdf': [('tool', 'pdfinfo')],
    'certificates': [('tool', 'openssl')],
    'ssh_keys': [('tool', 'ssh-keygen'), ('tool', 'gpg')],
    'terraform': [('tool', 'terraform')],
    'dockerfile': [('tool', 'docker'), ('daemon', 'docker')],
    'compose': [('tool', 'docker')],
    'ruff': [('venv', 'ruff')],
    'sql': [('venv', 'pglast')],
    'yaml_lint': [('venv', 'yamllint')],
    'dependencies': [('network', 'pypi.org')],
    'github': [('tool', 'gh'), ('login', 'gh')],
    'golang': [('tool', 'gofmt')],
    'c_cpp': [('tool', 'gcc')],
    'lua': [('tool', 'luac')],
    'helm': [('tool', 'helm')],
    'k8s_yaml': [('tool', 'kubectl')],
    'kotlin': [('tool', 'kotlinc')],
}
# Optional needs: a plugin works without them, with less (said in its Info view).
OPTIONAL = {('pdf', 'pdfinfo'), ('dockerfile', 'docker'), ('ssh_keys', 'gpg'),
            ('golang', 'gofmt'), ('c_cpp', 'gcc'), ('lua', 'luac'), ('helm', 'helm'), ('k8s_yaml', 'kubectl'), ('kotlin', 'kotlinc')}
FIX = {
    'pdfinfo': 'install poppler (brew install poppler; apt install poppler-utils)',
    'openssl': 'install OpenSSL 3 or later (brew install openssl; apt install openssl)',
    'ssh-keygen': 'install OpenSSH (it usually comes with the system)',
    'gpg': 'install GnuPG (brew install gnupg; apt install gnupg)',
    'terraform': 'install Terraform (developer.hashicorp.com/terraform/install)',
    'docker': 'install Docker (docs.docker.com/get-docker)',
    'gh': 'install the GitHub CLI (cli.github.com), then gh auth login',
    'uv': 'install uv (docs.astral.sh/uv)',
    'git': 'install git',
    'gofmt': 'install Go (go.dev/dl; gofmt ships with it)',
    'gcc': 'install a C compiler (apt install gcc; brew install gcc)',
    'luac': 'install Lua (apt install lua5.4; brew install lua; luac ships with it)',
    'helm': 'install Helm (helm.sh/docs/intro/install)',
    'kubectl': 'install kubectl (kubernetes.io/docs/tasks/tools)',
    'kotlinc': 'install the Kotlin compiler (kotlinlang.org/docs/command-line.html)',
}


class Report:
    def __init__(self):
        self.failed = False

    def section(self, title):
        print(f'\n{title}')

    def line(self, state, what, detail='', fix=''):
        """state: ok, missing (needed), warn, off (not enabled or optional and absent)."""
        if state == 'missing':
            self.failed = True
        print(f'  {state:<8} {what:<26} {detail}' + (f'  -> {fix}' if fix else ''))


def _version(argv, timeout=10):
    """The first line a program answers about its version, or None when it is not there or fails."""
    if not shutil.which(argv[0]):
        return None
    try:
        result = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    text = (result.stdout or result.stderr).strip().splitlines()
    return text[0].strip() if text and result.returncode == 0 else None


def _settings():
    """The merged settings (defaults, then settings.user.toml), or None without tomllib (Python < 3.11)."""
    try:
        import tomllib
    except ImportError:
        return None
    sys.path.insert(0, str(PROJECT))
    from editor.settings import merge
    raw = tomllib.loads((PROJECT / 'settings.toml').read_text(encoding='utf-8'))
    user = PROJECT / 'settings.user.toml'
    if user.exists():
        raw = merge(raw, tomllib.loads(user.read_text(encoding='utf-8')))
    return raw


def _core(report, venv):
    report.section('The editor')
    running = sys.version_info[:3]
    good = running >= MIN_PYTHON
    report.line('ok' if good else 'missing', 'python3', '.'.join(map(str, running)), '' if good else 'Python 3.11 or newer')
    for tool in ('uv', 'git'):
        found = _version([tool, '--version'])
        report.line('ok' if found else 'missing', tool, found or 'not found', '' if found else FIX[tool])
    pinned = '?'
    try:
        import tomllib
        pyproject = tomllib.loads((PROJECT / 'pyproject.toml').read_text(encoding='utf-8'))
        pinned = next((dep.split('==')[1] for dep in pyproject['project']['dependencies'] if dep.startswith('markdown==')), '?')
    except (OSError, KeyError, IndexError, ImportError):
        pass
    lock = PROJECT / 'uv.lock'
    report.line('ok' if lock.exists() else 'missing', 'uv.lock', 'present' if lock.exists() else 'missing', '' if lock.exists() else 'uv lock')
    python = Path(venv) / 'bin' / 'python'
    if not python.exists():
        report.line('missing', '.venv', f'{venv} not made', './lgp7 start (uv syncs it from uv.lock)')
    else:
        installed = _version([str(python), '-c', 'import markdown; print(markdown.__version__)'])
        same = installed == pinned
        report.line('ok' if same else 'warn', '.venv', f'{venv}: markdown {installed or "missing"} (pinned {pinned})', '' if same else './lgp7 start (uv re-syncs the venv)')
    from editor import vendor
    bad = vendor.check()
    total = len((PROJECT / 'static' / 'vendor' / 'SHA256SUMS').read_text().splitlines())
    report.line('ok' if not bad else 'missing', 'vendored files', f'{total - len(bad)} of {total} match SHA256SUMS', '' if not bad else 'python -m editor.vendor')


def _settings_section(report, settings):
    report.section('Settings')
    user = PROJECT / 'settings.user.toml'
    if settings is None:
        report.line('warn', 'settings', 'not read (needs Python 3.11 or newer)')
        return
    if not user.exists():
        report.line('ok', 'settings.user.toml', 'none yet: the first ./lgp7 start asks for the folder of your worktrees')
    else:
        roots = settings.get('roots') or [settings.get('root')]
        root = Path(str(roots[0])).expanduser()
        report.line('ok' if root.is_dir() else 'missing', 'root', str(root) + ('' if root.is_dir() else ' does not exist'),
                    '' if root.is_dir() else 'fix roots in settings.user.toml')
    port = int(settings.get('port', 8765))
    with socket.socket() as probe:
        taken = probe.connect_ex(('127.0.0.1', port)) == 0
    pid = PROJECT / '.editor.pid'
    if taken:
        report.line('ok' if pid.exists() else 'warn', 'port', f'{port}: in use' + (' (by this editor)' if pid.exists() else ' by another program'),
                    '' if pid.exists() else 'set another port in settings.user.toml')
    else:
        report.line('ok', 'port', f'{port}: free')
    token = PROJECT / '.mcp-token'
    report.line('ok', 'MCP token', '.mcp-token present' if token.exists() else 'made on the first ./lgp7 start')


def _need(kind, name, plugins_venv, cache):
    """(found, detail) for one need, asked once."""
    key = (kind, name)
    if key in cache:
        return cache[key]
    if kind == 'tool':
        argv = {'ssh-keygen': ['ssh', '-V'], 'gpg': ['gpg', '--version'], 'pdfinfo': ['pdfinfo', '-v'], 'openssl': ['openssl', 'version'],
                'terraform': ['terraform', 'version'], 'docker': ['docker', '--version'], 'gh': ['gh', '--version'],
                'gofmt': ['gofmt', '-h'], 'gcc': ['gcc', '--version'], 'luac': ['luac', '-v'],
                'helm': ['helm', 'version'], 'kubectl': ['kubectl', 'version', '--client'], 'kotlinc': ['kotlinc', '-version']}[name]
        found = _version(argv) if shutil.which(name) else None
        if name == 'openssl' and found and found.startswith('LibreSSL'):
            answer = (True, f'{found} (OpenSSL 3+ reads more curves, e.g. brainpool)')
        else:
            answer = (bool(found), found or 'not found')
    elif kind == 'venv':
        python = Path(plugins_venv) / 'bin' / 'python'
        if not python.exists():
            answer = (False, f'no plugins venv at {plugins_venv}')
        else:
            module = {'ruff': None}.get(name, name)
            if module is None:
                found = _version([str(Path(plugins_venv) / 'bin' / 'ruff'), '--version'])
            else:
                found = _version([str(python), '-c', f'import {module}; print({module}.__version__)'])
            shown = found if found and found.lower().startswith(name) else f'{name} {found}'
            answer = (bool(found), shown if found else f'{name} not installed')
    elif kind == 'daemon':
        found = _version(['docker', 'info', '--format', '{{.ServerVersion}}'], timeout=8) if shutil.which('docker') else None
        answer = (bool(found), f'daemon {found}' if found else 'daemon not running (read-only state not shown)')
    elif kind == 'login':
        ok = shutil.which('gh') and subprocess.run(['gh', 'auth', 'status'], capture_output=True, timeout=10, check=False).returncode == 0
        answer = (bool(ok), 'logged in' if ok else 'not logged in')
    else:
        answer = (True, 'not checked here (makes requests to it when its Info view opens)')
    cache[key] = answer
    return answer


def _plugins(report, settings, plugins_venv):
    report.section('Plugins')
    enabled = set((settings or {}).get('plugins', {}).get('enabled', []))
    shipped = sorted(path.stem for path in (PROJECT / 'plugins').glob('*.py'))
    cache = {}
    for name in shipped:
        needs = NEEDS.get(name, [])
        results = [(kind, need, *_need(kind, need, plugins_venv, cache)) for kind, need in needs]
        missing = [(kind, need, detail) for kind, need, found, detail in results if not found and (name, need) not in OPTIONAL]
        weaker = [(kind, need, detail) for kind, need, found, detail in results if not found and (name, need) in OPTIONAL]
        details = '; '.join(detail for *_, detail in [(k, n, d) for k, n, f, d in results]) or 'needs nothing more'
        if name not in enabled:
            state = 'off'
            fix = 'uv sync --project plugins, then enable it in settings.user.toml' if any(k == 'venv' for k, _ in needs) else 'enable it in settings.user.toml'
            if missing:
                fix = FIX.get(missing[0][1], fix) if missing[0][0] != 'venv' else 'uv sync --project plugins'
            report.line(state, name, details, fix)
            continue
        if missing:
            kind, need, _ = missing[0]
            report.line('warn', name, details, 'uv sync --project plugins' if kind == 'venv' else 'gh auth login' if kind == 'login' else FIX.get(need, ''))
        elif weaker:
            report.line('ok', name, f'{details} (works with less)')
        else:
            report.line('ok', name, details)


def main(argv=None):
    parser = argparse.ArgumentParser(description='What the editor and its plugins need, and whether this machine has it.')
    parser.add_argument('--venv', default=str(PROJECT / '.venv'))
    parser.add_argument('--plugins-venv', default=str(PROJECT / 'plugins' / '.venv'))
    args = parser.parse_args(argv)
    report = Report()
    print(f'Editor at {PROJECT}')
    _core(report, args.venv)
    settings = _settings()
    _settings_section(report, settings)
    _plugins(report, settings, args.plugins_venv)
    print('\nok: ready · missing: the editor needs it · warn: enabled, but short of something · off: not enabled')
    return 1 if report.failed else 0


if __name__ == '__main__':
    sys.exit(main())
