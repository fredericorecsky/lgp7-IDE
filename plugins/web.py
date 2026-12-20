"""Web: CSS and JavaScript facts for the Info view, counted from the text (nothing is run or fully parsed, so the
numbers are close, not exact). CSS: rules, selectors, at-rules, custom properties, colours, url() references,
!important. JS/TS: functions, classes, imports and exports, whether it looks minified.
Settings: none.
"""

import re

from editor.plugin_api import Section

LANGUAGES = {'css', 'scss', 'javascript', 'typescript'}


def file_info(file, api):
    text = api.read(file)
    lines = text.splitlines() or ['']
    minified = max(len(line) for line in lines) > 500 and len(lines) < 20
    if file.language in ('css', 'scss'):
        return Section('CSS', _css(text) + [('Looks minified', 'yes' if minified else 'no')])
    return Section('JavaScript' if file.language == 'javascript' else 'TypeScript', _js(text) + [('Looks minified', 'yes' if minified else 'no')])


def _css(text):
    code = re.sub(r'/\*.*?\*/', '', text, flags=re.DOTALL)
    selectors = [part.strip() for block in re.findall(r'([^{}@;]+)\{', code) for part in block.split(',') if part.strip()]
    at_rules = sorted({name for name in re.findall(r'@([a-z-]+)', code)})
    colours = set(re.findall(r'#[0-9a-fA-F]{3,8}\b|rgba?\([^)]*\)|hsla?\([^)]*\)', code))
    urls = re.findall(r'url\(\s*[\'"]?([^\'")]+)', code)
    return [
        ('Rules', str(code.count('{'))),
        ('Selectors', str(len(selectors))),
        ('At-rules', ', '.join(f'@{name}' for name in at_rules) or 'none'),
        ('Custom properties', str(len(set(re.findall(r'(--[\w-]+)\s*:', code))))),
        ('Distinct colours', str(len(colours))),
        ('url() references', ', '.join(urls[:10]) + (' …' if len(urls) > 10 else '') if urls else 'none'),
        ('!important', str(code.count('!important'))),
    ]


def _js(text):
    code = re.sub(r'/\*.*?\*/|//[^\n]*', '', text, flags=re.DOTALL)
    imports = sorted(set(re.findall(r'''(?:import|export)\s[^'"]*?from\s+['"]([^'"]+)['"]|import\s*\(\s*['"]([^'"]+)['"]''', code)))
    sources = sorted({first or second for first, second in imports})
    functions = len(re.findall(r'\bfunction\b|=>', code))
    return [
        ('Functions (incl. arrows)', str(functions)),
        ('Classes', str(len(re.findall(r'\bclass\s+\w', code)))),
        ('Imports from', ', '.join(sources) or 'none'),
        ('Exports', str(len(re.findall(r'\bexport\b', code)))),
        ('Module', 'yes (import/export)' if re.search(r'^\s*(import|export)\b', code, re.MULTILINE) else 'no'),
    ]
