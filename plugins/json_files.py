"""JSON: syntax while typing and when a file opens (an error at its line and column; a save is never refused), and in
the Info view the document's shape. Standard library only.

JSON with comments (tsconfig, jsconfig, .vscode/*.json, devcontainer.json, *.jsonc) has its comments and trailing
commas taken out before the check. JSON Lines (.jsonl, .ndjson): every line on its own. GeoJSON: features and
geometry types. package.json, composer.json: name, version, scripts. A "$schema" is named.
Settings: none.
"""

import json
import re

from editor.plugin_api import Problem, Section

LANGUAGES = {'json'}
EXTENSIONS = {'json', 'jsonc', 'jsonl', 'ndjson', 'geojson'}
WITH_COMMENTS = re.compile(r'(^|/)(tsconfig|jsconfig)[\w.-]*\.json$|(^|/)\.?devcontainer\.json$|(^|/)\.vscode/[^/]+\.json$|\.jsonc$')
# Comments and trailing commas, outside strings: strings are matched first and kept.
JSONC = re.compile(r'("(?:\\.|[^"\\])*")|//[^\n]*|/\*.*?\*/|,(\s*[}\]])', re.DOTALL)


def _kind(file):
    name = file.path.rsplit('/', 1)[-1]
    if name.endswith(('.jsonl', '.ndjson')):
        return 'lines'
    if WITH_COMMENTS.search(file.path):
        return 'comments'
    return 'json'


def _strip(text):
    """JSON with comments as JSON: comments blanked (keeping line and column numbers), trailing commas removed."""
    def keep(found):
        if found.group(1):
            return found.group(1)
        if found.group(2):
            return ' ' + found.group(2)
        return re.sub(r'[^\n]', ' ', found.group(0))
    return JSONC.sub(keep, text)


def problems(file, text):
    kind = _kind(file)
    if kind == 'lines':
        found = []
        for number, line in enumerate(text.splitlines(), 1):
            if line.strip():
                try:
                    json.loads(line)
                except json.JSONDecodeError as error:
                    found.append(Problem(line=number, column=error.colno, message=error.msg))
        return found
    try:
        json.loads(_strip(text) if kind == 'comments' else text)
    except json.JSONDecodeError as error:
        return [Problem(line=error.lineno, column=error.colno, message=error.msg)]
    return []


def on_file_changed(event, api):
    api.report(event.file, problems(event.file, event.data['text']))


def on_file_read(event, api):
    api.report(event.file, problems(event.file, api.read(event.file)))


def _shape(value, depth=1):
    """(deepest nesting, values counted) of a parsed document."""
    if isinstance(value, dict):
        inner = [_shape(item, depth + 1) for item in value.values()]
    elif isinstance(value, list):
        inner = [_shape(item, depth + 1) for item in value]
    else:
        return depth, 1
    return max((found[0] for found in inner), default=depth), 1 + sum(found[1] for found in inner)


def _type(value):
    return {dict: 'object', list: 'array', str: 'string', bool: 'boolean', type(None): 'null'}.get(type(value), 'number')


def file_info(file, api):
    text = api.read(file)
    kind = _kind(file)
    errors = problems(file, text)
    if kind == 'lines':
        lines = [line for line in text.splitlines() if line.strip()]
        rows = [('Format', 'JSON Lines'), ('Records', str(len(lines))), ('Invalid lines', str(len(errors)))]
        if errors:
            rows.append(('First error', f'line {errors[0].line}: {errors[0].message}'))
        return Section('JSON', rows)
    if errors:
        return Section('JSON', [('Syntax', f'line {errors[0].line}, column {errors[0].column}: {errors[0].message}')])
    document = json.loads(_strip(text) if kind == 'comments' else text)
    depth, values = _shape(document)
    rows = [('Syntax', 'parses' + (' (comments and trailing commas allowed)' if kind == 'comments' else '')), ('Top level', _type(document))]
    if isinstance(document, dict):
        keys = list(document)
        rows.append(('Keys', f"{len(keys)}: {', '.join(keys[:30])}{' …' if len(keys) > 30 else ''}"))
    elif isinstance(document, list):
        types = sorted({_type(item) for item in document})
        rows.append(('Items', f"{len(document)} ({', '.join(types) or 'empty'})"))
    rows += [('Depth', str(depth)), ('Values', f'{values:,}')]
    if isinstance(document, dict):
        if document.get('$schema'):
            rows.append(('Schema', str(document['$schema'])))
        if document.get('type') == 'FeatureCollection' and isinstance(document.get('features'), list):
            geometries = sorted({(feature.get('geometry') or {}).get('type', 'none') for feature in document['features'] if isinstance(feature, dict)})
            properties = sorted({key for feature in document['features'] if isinstance(feature, dict) for key in (feature.get('properties') or {})})
            rows += [('GeoJSON', f"{len(document['features'])} features: {', '.join(geometries)}"), ('Properties', ', '.join(properties[:30]) or 'none')]
        if file.path.rsplit('/', 1)[-1] in ('package.json', 'composer.json'):
            for key in ('name', 'version'):
                if document.get(key):
                    rows.append((key.capitalize(), str(document[key])))
            if isinstance(document.get('scripts'), dict):
                rows.append(('Scripts', ', '.join(document['scripts'])))
    return Section('JSON', rows)
