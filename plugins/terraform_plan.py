"""Terraform plans: what a saved plan will do, read without running anything.

Two kinds of file: the binary plan (`terraform plan -out=plan.out`: a zip holding the plan as protobuf, the state
before it, and the configuration), and the plan's text output (`plan.out.txt`, colours included).

Never shown, whatever the file holds: values. A binary plan carries state attributes, variable values and even
sensitive outputs in clear; only addresses, actions, reasons, provider names, output names and counts leave this
plugin. Zip members are size-checked before reading; only the plan and the state are read.
Settings: max_member_bytes (default 50000000).
"""

import json
import re
import zipfile

from editor.plugin_api import Section

EXTENSIONS = {'out', 'tfplan', 'txt', 'plan'}
LANGUAGES = {'ansi'}
ANSI = re.compile(r'\x1b\[[0-9;]*m')
# planfile.proto: Action and ResourceInstanceActionReason, by number.
ACTIONS = {0: 'no-op', 1: 'create', 2: 'read', 3: 'update', 5: 'delete', 6: 'replace (destroy first)',
           7: 'replace (create first)', 8: 'forget'}
REASONS = {1: 'tainted', 2: 'replace requested', 3: 'cannot update in place', 4: 'no longer in configuration'}
TEXT_ACTIONS = {
    'will be created': 'create', 'will be updated in-place': 'update', 'will be destroyed': 'delete',
    'must be replaced': 'replace', 'will be read during apply': 'read', 'will no longer be managed': 'forget',
}


def file_info(file, api):
    if zipfile.is_zipfile(file.absolute):
        with zipfile.ZipFile(file.absolute) as plan:
            if 'tfplan' in plan.namelist():
                return _binary(plan, api.settings.get('max_member_bytes', 50_000_000))
        return None
    text = ANSI.sub('', api.read(file))
    if 'Terraform will perform' in text or 'No changes.' in text or re.search(r'^Plan: \d+ to add', text, re.MULTILINE):
        return _text(text)
    return None


# The binary plan

def _binary(plan, limit):
    sizes = {member.filename: member.file_size for member in plan.infolist()}
    too_big = [name for name in ('tfplan', 'tfstate') if sizes.get(name, 0) > limit]
    if too_big:
        return Section('Terraform plan', [('Not read', f"{', '.join(too_big)} larger than {limit} bytes")])
    fields = _message(plan.read('tfplan'))
    changes = [_change(_message(raw)) for number, raw in fields if number == 3]
    outputs = [_output(_message(raw)) for number, raw in fields if number == 4]
    version = next((raw.decode() for number, raw in fields if number == 14), '?')
    rows = [('Terraform', version), ('Summary', _summary([action for _, action, _, _ in changes]))]
    if any(number == 20 and raw for number, raw in fields):
        rows.append(('Errored', 'yes: the plan is incomplete'))
    mode = next((raw for number, raw in fields if number == 17), 0)
    if mode:
        rows.append(('Mode', {1: 'destroy', 2: 'refresh only'}.get(mode, str(mode))))
    sections = [Section('Terraform plan', rows)]
    acting = [(address, action, reason, provider) for address, action, reason, provider in changes if action != 'no-op']
    if acting:
        sections.append(Section('Resource changes', [
            (address, action + (f' ({reason})' if reason else '') + f' · {provider}') for address, action, reason, provider in acting
        ]))
    unchanged = len(changes) - len(acting)
    if outputs:
        sections.append(Section('Output changes', [(name, action + (' · sensitive' if sensitive else '')) for name, action, sensitive in outputs]))
    sections.append(Section('Plan file', _contents(plan, sizes, unchanged)))
    return sections


def _contents(plan, sizes, unchanged):
    """What else the zip says without its values: the prior state's size and the configuration's files."""
    rows = [('Resources unchanged', str(unchanged))]
    if 'tfstate' in sizes:
        state = json.loads(plan.read('tfstate'))
        resources = state.get('resources', [])
        rows += [('State before', f"serial {state.get('serial')}, {len(resources)} resources, written by Terraform {state.get('terraform_version')}")]
    config = [name.split('/', 2)[-1] for name in sizes if name.startswith('tfconfig/') and name.endswith('.tf')]
    if config:
        rows.append(('Configuration files', ', '.join(sorted(config))))
    if '.terraform.lock.hcl' in sizes:
        lock = plan.read('.terraform.lock.hcl').decode('utf-8', 'replace')
        providers = re.findall(r'provider\s+"([^"]+)"\s*\{\s*version\s*=\s*"([^"]+)"', lock)
        rows.append(('Providers', ', '.join(f'{name} {version}' for name, version in providers) or 'built-in only'))
    return rows


def _change(fields):
    """A ResourceInstanceChange: address (13), provider (8), change (9: its field 1 is the action), reason (12)."""
    address = next((raw.decode() for number, raw in fields if number == 13 and isinstance(raw, bytes)), '?')
    deposed = next((raw.decode() for number, raw in fields if number == 7 and isinstance(raw, bytes)), '')
    provider = next((raw.decode() for number, raw in fields if number == 8 and isinstance(raw, bytes)), '')
    change = next((_message(raw) for number, raw in fields if number == 9 and isinstance(raw, bytes)), [])
    action = next((raw for number, raw in change if number == 1 and isinstance(raw, int)), 0)
    reason = next((raw for number, raw in fields if number == 12 and isinstance(raw, int)), 0)
    name = re.search(r'"([^"]+)"', provider)
    if deposed:
        address += f' (deposed {deposed})'
    return address, ACTIONS.get(action, f'action {action}'), REASONS.get(reason, ''), name.group(1) if name else provider


def _output(fields):
    """An OutputChange: name (1), change (2: its field 1 is the action), sensitive (3). Its value is not read."""
    name = next((raw.decode() for number, raw in fields if number == 1 and isinstance(raw, bytes)), '?')
    change = next((_message(raw) for number, raw in fields if number == 2 and isinstance(raw, bytes)), [])
    action = next((raw for number, raw in change if number == 1 and isinstance(raw, int)), 0)
    sensitive = any(number == 3 and raw for number, raw in fields)
    return name, ACTIONS.get(action, f'action {action}'), sensitive


def _summary(actions):
    add = sum(action in ('create',) or action.startswith('replace') for action in actions)
    change = actions.count('update')
    destroy = sum(action == 'delete' or action.startswith('replace') for action in actions)
    parts = [f'{add} to add, {change} to change, {destroy} to destroy']
    for extra in ('read', 'forget'):
        if actions.count(extra):
            parts.append(f'{actions.count(extra)} to {extra}')
    return ', '.join(parts)


def _message(data):
    """A protobuf message as [(field number, int or bytes)], without its schema."""
    fields, position = [], 0
    while position < len(data):
        key, position = _varint(data, position)
        number, kind = key >> 3, key & 7
        if kind == 0:
            value, position = _varint(data, position)
        elif kind == 2:
            length, position = _varint(data, position)
            value, position = data[position:position + length], position + length
        elif kind == 1:
            value, position = data[position:position + 8], position + 8
        elif kind == 5:
            value, position = data[position:position + 4], position + 4
        else:
            break
        fields.append((number, value))
    return fields


def _varint(data, position):
    value = shift = 0
    while position < len(data):
        byte = data[position]
        position += 1
        value |= (byte & 0x7F) << shift
        shift += 7
        if not byte & 0x80:
            break
    return value, position


# The text output

def _text(text):
    changes = []
    for address, words in re.findall(r'^\s*# (\S+) (will be [\w -]+|must be replaced|will no longer be managed)', text, re.MULTILINE):
        action = next((name for phrase, name in TEXT_ACTIONS.items() if words.startswith(phrase)), words)
        changes.append((address, action))
    summary = re.search(r'^Plan: (.+)$', text, re.MULTILINE)
    rows = [('Summary', summary.group(1) if summary else 'No changes.' if 'No changes.' in text else '?')]
    for kind in ('Warning', 'Error'):
        count = len(re.findall(rf'^│? ?{kind}: ', text, re.MULTILINE))
        if count:
            rows.append((f'{kind}s', str(count)))
    outputs = re.search(r'^Changes to Outputs:\n(.*?)(?:\n\n|\Z)', text, re.MULTILINE | re.DOTALL)
    sections = [Section('Terraform plan (text)', rows)]
    if changes:
        sections.append(Section('Resource changes', changes))
    if outputs:
        names = re.findall(r'^\s*([~+-]|-/\+)\s+([\w-]+)\s*=', outputs.group(1), re.MULTILINE)
        sections.append(Section('Output changes', [(name, {'+': 'create', '-': 'delete', '~': 'update'}.get(sign, sign)) for sign, name in names]))
    return sections
