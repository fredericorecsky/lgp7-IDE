"""Terraform: HCL syntax and formatting for .tf, .tfvars and .hcl, and the providers of .terraform.lock.hcl.

Safety first: the one Terraform command ever run is the formatter, `terraform fmt -no-color -`, reading the text on
stdin and answering on stdout. It writes no file, starts in a temporary folder (never the worktree, so no state,
backend, .terraform or provider is near it), with the version check off. Nothing else is run: no init, validate,
plan, show or apply. The lock file is read as text. A .tfvars file shows variable names, never their values
(nor a formatting diff, which would).

While typing and on save: a syntax error is an error (on save it refuses the save); text terraform fmt would
change is a warning. With format_on_save, a save writes the formatted text instead.
Settings: binary (default "terraform"), format_on_save (default false).
"""

import difflib
import re
import tempfile

from editor.plugin_api import Problem, Section, Verdict

LANGUAGES = {'terraform'}
FMT = ('fmt', '-no-color', '-')
# The environment of that one command: no update check, no prompts.
QUIET = {'CHECKPOINT_DISABLE': '1', 'TF_IN_AUTOMATION': '1', 'TF_INPUT': '0'}
ERROR = re.compile(r'Error: (?P<summary>.+?)\n\n\s*on <stdin> line (?P<line>\d+)(?:, in [^\n]*)?:\n(?P<context>(?:.*\n)*?)\n(?P<detail>[^\n].*?)(?=\n\nError: |\Z)', re.DOTALL)
BLOCK = re.compile(r'^(resource|data|module|variable|output|provider|locals|terraform|moved|import|check|removed)\b\s*("([^"]+)")?\s*("([^"]+)")?', re.MULTILINE)


def _terraform(api):
    return api.which(api.settings.get('binary', 'terraform'))


def _fmt(api, text):
    """(formatted text or None, problems): terraform fmt on the text, and nothing else."""
    terraform = _terraform(api)
    if not terraform:
        return None, []
    result = api.run([terraform, *FMT], cwd=tempfile.gettempdir(), input=text, timeout=10, env=QUIET)
    if result.returncode == 0:
        if result.stdout == text:
            return text, []
        first = next((i for i, (a, b) in enumerate(zip(text.splitlines(), result.stdout.splitlines()), 1) if a != b), 1)
        return result.stdout, [Problem(line=first, message='not formatted as terraform fmt would (from this line)', severity='warning')]
    problems = [
        Problem(line=int(found['line']), message=f"{found['summary']}: {' '.join(found['detail'].split())}")
        for found in ERROR.finditer(result.stderr + result.stdout)
    ]
    return None, problems or [Problem(line=1, message=(result.stderr or result.stdout).strip()[:300] or 'terraform fmt failed')]


def _is_lock(file):
    return file.path.rsplit('/', 1)[-1] == '.terraform.lock.hcl'


def before_save(file, text, api):
    if _is_lock(file):
        return None
    formatted, problems = _fmt(api, text)
    if formatted is not None and api.settings.get('format_on_save', False):
        return Verdict(text=formatted)
    return Verdict(problems=problems)


def on_file_changed(event, api):
    if not _is_lock(event.file):
        api.report(event.file, _fmt(api, event.data['text'])[1])


def file_info(file, api):
    text = api.read(file)
    if _is_lock(file):
        return _lock(text)
    formatted, problems = _fmt(api, text)
    errors = [problem for problem in problems if problem.severity == 'error']
    rows = [
        ('Syntax', f'line {errors[0].line}: {errors[0].message}' if errors else 'parses' if formatted is not None else 'not checked (terraform not found)'),
        ('Formatted', '—' if formatted is None else 'yes' if formatted == text else 'no: terraform fmt would change it'),
    ]
    sections = []
    if file.path.endswith('.tfvars'):
        names = re.findall(r'^\s*([A-Za-z_][\w-]*)\s*=', text, re.MULTILINE)
        rows.append(('Variables set', ', '.join(names) or 'none'))
    else:
        rows += _blocks(text)
    sections.append(Section('Terraform', rows))
    # The diff would show a .tfvars file's values: its names are all it shows.
    if formatted is not None and formatted != text and not file.path.endswith('.tfvars'):
        diff = difflib.unified_diff(text.splitlines(), formatted.splitlines(), 'as saved', 'after terraform fmt', lineterm='')
        sections.append(Section('terraform fmt would change', text='\n'.join(diff)))
    return sections


def _blocks(text):
    """The file's top-level blocks: how many of each, resource and data types, module sources, provider versions."""
    counts, types, modules = {}, {}, []
    for match in BLOCK.finditer(text):
        kind = match.group(1)
        counts[kind] = counts.get(kind, 0) + 1
        if kind in ('resource', 'data') and match.group(3):
            types[match.group(3)] = types.get(match.group(3), 0) + 1
        if kind == 'module' and match.group(3):
            source = re.search(r'source\s*=\s*"([^"]+)"', text[match.end():match.end() + 2000])
            modules.append(f"{match.group(3)} ({source.group(1) if source else '?'})")
    rows = [('Blocks', ', '.join(f'{count} {kind}' for kind, count in counts.items()) or 'none')]
    if types:
        rows.append(('Resource and data types', ', '.join(f'{name} × {count}' for name, count in sorted(types.items()))))
    if modules:
        rows.append(('Modules', ', '.join(modules)))
    required = re.search(r'required_version\s*=\s*"([^"]+)"', text)
    if required:
        rows.append(('Terraform version', required.group(1)))
    providers = re.findall(r'^\s*([\w-]+)\s*=\s*\{\s*source\s*=\s*"([^"]+)"(?:\s*version\s*=\s*"([^"]+)")?', text, re.MULTILINE)
    if providers:
        rows.append(('Required providers', ', '.join(f'{source} {version}'.strip() for _, source, version in providers)))
    return rows


def _lock(text):
    """The providers terraform init locked: version, constraints, and how many hashes of each kind."""
    rows = []
    for name, body in re.findall(r'provider\s+"([^"]+)"\s*\{(.*?)\n\}', text, re.DOTALL):
        version = re.search(r'version\s*=\s*"([^"]+)"', body)
        constraints = re.search(r'constraints\s*=\s*"([^"]+)"', body)
        hashes = re.findall(r'"(h1|zh):', body)
        kinds = ', '.join(f"{hashes.count(kind)} {kind}" for kind in ('h1', 'zh') if hashes.count(kind))
        value = version.group(1) if version else '?'
        if constraints:
            value += f' (constraints {constraints.group(1)})'
        rows.append((name, f'{value}; hashes: {kinds or "none"}'))
    return Section('Locked providers', rows or [('Providers', 'none')])
