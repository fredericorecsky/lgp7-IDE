"""Makefile: its targets in the Info view, read from the text (make is never run).

Each target with its description (a `## text` after it on its line, or the `#` comments just above, up to the
first usage example: a comment line starting with `make `), its prerequisites, how many recipe lines, and whether
it is phony; then the default goal, the variables defined (names only) and the files included. Pattern and
special targets (%.o, .PHONY) are left out of the list.
Files: Makefile, makefile, GNUmakefile, *.mk.
Settings: none.
"""

import re

from editor.plugin_api import Section

EXTENSIONS = {'mk'}
LANGUAGES = {'shell'}
NAMES = {'Makefile', 'makefile', 'GNUmakefile'}
# A rule: targets, one or two colons (not := or ::=), then its prerequisites (and maybe `; recipe`).
RULE = re.compile(r'^([^\s:=#][^:=#]*?)\s*::?(?![=])\s*([^;#]*?)\s*(?:;.*?)?\s*(?:##\s*(.*))?$')
VARIABLE = re.compile(r'^(?:export\s+|override\s+)?([A-Za-z_][\w.-]*)\s*(?::{1,3}=|\?=|\+=|!=|=)')
INCLUDE = re.compile(r'^-?s?include\s+(.+)$')


def file_info(file, api):
    name = file.path.rsplit('/', 1)[-1]
    if name not in NAMES and not name.endswith('.mk'):
        return None
    lines = api.read(file).replace('\\\n', ' ').splitlines()
    targets, phony, variables, includes, default = [], set(), [], [], None
    comments = []
    index = 0
    while index < len(lines):
        line = lines[index]
        index += 1
        if line.startswith('\t'):
            continue
        stripped = line.strip()
        if stripped.startswith('#'):
            comments.append(stripped.lstrip('#').strip())
            continue
        if not stripped:
            comments = []
            continue
        if (found := INCLUDE.match(stripped)):
            includes.append(found.group(1).strip())
        elif (found := VARIABLE.match(stripped)):
            variables.append(found.group(1))
            if found.group(1) == '.DEFAULT_GOAL':
                default = stripped.split('=', 1)[1].strip()
        elif (found := RULE.match(stripped)):
            names, prerequisites, described = found.group(1).split(), found.group(2).split(), found.group(3)
            if names and names[0] == '.PHONY':
                phony.update(prerequisites)
            else:
                recipe = 0
                while index < len(lines) and (lines[index].startswith('\t') or not lines[index].strip()):
                    recipe += bool(lines[index].strip())
                    index += 1
                prose = []
                for comment in comments:
                    if comment.startswith('make '):
                        break
                    prose.append(comment)
                description = described or ' '.join(line for line in prose if line)
                for target in names:
                    if not target.startswith('.') and '%' not in target:
                        targets.append((target, description, prerequisites, recipe))
                        default = default or target
        comments = []
    if not targets:
        return Section('Makefile', [('Targets', 'none')])
    rows = []
    for target, description, prerequisites, recipe in targets:
        details = [description or '—']
        if prerequisites:
            details.append(f"needs {', '.join(prerequisites)}")
        details.append(f"{recipe} command{'s' if recipe != 1 else ''}" if recipe else 'no commands')
        if target in phony:
            details.append('phony')
        rows.append((target, ' · '.join(details)))
    summary = [
        ('Targets', f'{len(targets)} ({sum(target in phony for target, *_ in targets)} phony, {sum(bool(d) for _, d, _, _ in targets)} described)'),
        ('Default goal', f'{default} (make with no target)'),
    ]
    if variables:
        summary.append(('Variables', ', '.join(dict.fromkeys(variables))))
    if includes:
        summary.append(('Includes', ', '.join(includes)))
    return [Section('Makefile', summary), Section('Targets', rows)]
