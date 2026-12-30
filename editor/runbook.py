"""A runbook note (or a Markdown file) as one Markdown entity.

The entity is the Markdown itself: a frontmatter block with `type: ops.runbook` (plus an optional `title:`), then
the body. Every fenced code block in the body is one step's command; the paragraph (or heading) right before the
block is what the command does — the step's brief. Step state (done, pasted result) is not part of the Markdown:
notes keep it beside it (Session), a runbook opened from a file keeps it in memory only — the file is never written.

parse() and serialize() are the whole contract; editor/session.py stores `text` = the Markdown and the steps column
as state only ([{n, done, result}]), and merges the two back with merge_state(). The same parser rules apply to
Markdown files opened in a tab (the front end checks is_runbook() on the file's text).
"""

import re

RUNBOOK_TYPE = 'ops.runbook'

# Hard limits, so a runbook cannot bloat.
MAX_MARKDOWN = 200_000
MAX_STEPS = 50
MAX_STEP_TEXT = 4000
MAX_STEP_COMMAND = 4000
MAX_VARS = 20  # variables declared in the frontmatter's vars: block
MAX_VAR_NAME = 40
MAX_VAR_VALUE = 200

_FRONTMATTER = re.compile(r'\A---\r?\n(.*?)\r?\n---(?:\r?\n|\Z)', re.DOTALL)
_KEY_VALUE = re.compile(r'([A-Za-z_-]+)\s*:\s*(.*)')
_VAR_LINE = re.compile(r'([A-Za-z_][A-Za-z0-9_]*)\s*:\s*(.*)')
_FENCE = re.compile(r'^(```+|~~~+)\s*(\S*)')
_VAR_NAME = re.compile(r'[A-Za-z_][A-Za-z0-9_]*\Z')
_FILL = re.compile(r'(\$*)\$\{([A-Za-z_][A-Za-z0-9_]*)\}')  # ${name} and its $$ escape; $name and ${name:-…} never match


def frontmatter(text: str) -> dict | None:
    """The leading --- block's key: value pairs (simple YAML subset), or None when there is none. A `vars:` key
    takes the indented `name: value` lines that follow it as a nested block (data['vars'] = {name: default})."""
    match = _FRONTMATTER.match(text or '')
    if not match:
        return None
    data = {}
    lines = match.group(1).splitlines()
    index = 0
    while index < len(lines):
        found = _KEY_VALUE.match(lines[index].strip())
        if found and found.group(1).lower() == 'vars':
            variables = {}
            index += 1
            while index < len(lines) and (lines[index].startswith((' ', '\t')) or not lines[index].strip()):
                entry = _VAR_LINE.match(lines[index].strip())
                if entry:
                    variables[entry.group(1)] = entry.group(2).strip().strip('"\'')
                elif lines[index].strip():
                    raise ValueError(f'not a variable line in vars:: {lines[index].strip()!r}')
                index += 1
            data['vars'] = variables
            continue
        if found:
            data[found.group(1).lower()] = found.group(2).strip().strip('"\'')
        index += 1
    return data


def is_runbook(text: str) -> bool:
    """True when the Markdown's frontmatter says type: ops.runbook."""
    data = frontmatter(text or '')
    return bool(data) and data.get('type') == RUNBOOK_TYPE


def strip_frontmatter(text: str) -> str:
    return _FRONTMATTER.sub('', text or '', count=1)


def _blocks(body: str) -> list[tuple[str, str]]:
    """The body as (kind, text) blocks, blank-line separated; a fenced code block is one 'code' block (blank lines
    inside the fence included), anything else 'para' (a heading, a list, a quote all count as one block)."""
    blocks = []
    current: list[str] = []
    fence: str | None = None
    for line in body.splitlines():
        found = _FENCE.match(line) if fence is None else None
        if fence is None and found:
            if current:
                blocks.append(('para', '\n'.join(current)))
                current = []
            fence = found.group(1)[0] * len(found.group(1))
            current = [line]
        elif fence is not None and line.strip().startswith(fence) and len(line.strip()) >= len(fence):
            current.append(line)
            blocks.append(('code', '\n'.join(current)))
            current = []
            fence = None
        elif fence is not None:
            current.append(line)
        elif not line.strip():
            if current:
                blocks.append(('para', '\n'.join(current)))
                current = []
        else:
            current.append(line)
    if current:
        blocks.append(('code' if fence else 'para', '\n'.join(current)))
    return blocks


def _brief(blocks: list[tuple[str, str]], index: int) -> str:
    """What the code block at `index` does: the block right before it — a paragraph, or a heading (without the #s);
    '' when there is none (another code block, a list, …)."""
    if index == 0:
        return ''
    kind, text = blocks[index - 1]
    if kind != 'para':
        return ''
    return re.sub(r'^#+\s*', '', text).strip()


def variables_of(command: str, declared: dict) -> list[str]:
    """The declared variable names a command uses (${name}); a $$ escape and ${name:-…} do not count."""
    used = []
    for match in _FILL.finditer(command or ''):
        if match.group(1):  # $${name}: escaped, a shell variable on purpose
            continue
        if match.group(2) in declared and match.group(2) not in used:
            used.append(match.group(2))
    return used


def fill(command: str, values: dict) -> tuple[str, list[str]]:
    """Fill a command's ${name} placeholders with values — the keys of `values` are the DECLARED variables (an
    undeclared ${HOME} is not in values and stays untouched, as do $name and ${name:-…}): returns (text, missing),
    a declared placeholder without a value left as it is and listed in missing. $${name} becomes the literal
    ${name}."""
    missing: list[str] = []

    def repl(match: re.Match) -> str:
        dollars, name = match.group(1), match.group(2)
        if dollars:
            return '${' + name + '}'
        if name not in (values or {}):
            return match.group(0)  # not declared: shell syntax
        value = values.get(name)
        if value:
            return str(value)
        missing.append(name)
        return match.group(0)

    return _FILL.sub(repl, command or ''), missing


def set_vars(text: str, values: dict) -> str:
    """Rewrite only the frontmatter's vars: block with these values (the block is added when there is none); every
    other frontmatter line and the whole body stay as they are."""
    match = _FRONTMATTER.match(text or '')
    if not match:
        return text
    head = match.group(0)
    eol = head[len(head.rstrip('\r\n')):]
    lines = match.group(1).splitlines()
    out: list[str] = []
    index = 0
    replaced = False
    while index < len(lines):
        found = _KEY_VALUE.match(lines[index].strip())
        if found and found.group(1).lower() == 'vars':
            index += 1
            while index < len(lines) and (lines[index].startswith((' ', '\t')) or not lines[index].strip()):
                index += 1
            out.extend(_vars_block(values))
            replaced = True
            continue
        out.append(lines[index])
        index += 1
    if not replaced:
        out.extend(_vars_block(values))
    return '---\n' + '\n'.join(out) + '\n---' + eol + text[match.end():]


def _vars_block(values: dict) -> list[str]:
    return ['vars:'] + [f'  {name}: {value if value is not None else ""}' for name, value in values.items()]


def _checked_vars(raw) -> dict:
    """The frontmatter's vars: block, validated (names, caps): {name: default or None}."""
    if not isinstance(raw, dict):
        return {}
    if len(raw) > MAX_VARS:
        raise ValueError(f'a runbook declares at most {MAX_VARS} variables')
    out = {}
    for name, default in raw.items():
        name = str(name)
        if not _VAR_NAME.match(name) or len(name) > MAX_VAR_NAME:
            raise ValueError(f'a variable name is up to {MAX_VAR_NAME} letters/digits/_, starting with a letter or _')
        default = str(default or '') or None
        if default is not None and len(default) > MAX_VAR_VALUE:
            raise ValueError(f'a variable default is at most {MAX_VAR_VALUE} characters')
        out[name] = default
    return out


def parse(text: str) -> dict:
    """The runbook in a Markdown entity: {'title', 'vars', 'steps': [{'text', 'command', 'variables'}]} — steps in
    document order, the command the fenced block's content, the brief the paragraph/heading before it, variables
    the declared names the command uses. ValueError at the hard limits (a runbook is at least one command block,
    at most MAX_STEPS, each part within its cap, the whole within MAX_MARKDOWN)."""
    text = str(text or '')
    if len(text) > MAX_MARKDOWN:
        raise ValueError(f'a runbook is at most {MAX_MARKDOWN} characters')
    data = frontmatter(text) or {}
    title = (data.get('title') or '').strip() or None
    variables = _checked_vars(data.get('vars'))
    body = strip_frontmatter(text)
    blocks = _blocks(body)
    if not title:
        for kind, block in blocks:
            if kind == 'para' and block.lstrip().startswith('#'):
                title = re.sub(r'^#+\s*', '', block).strip() or None
                break
    steps = []
    for index, (kind, block) in enumerate(blocks):
        if kind != 'code':
            continue
        lines = block.splitlines()
        command = '\n'.join(lines[1:-1]).strip('\n')
        brief = _brief(blocks, index)
        if len(brief) > MAX_STEP_TEXT:
            raise ValueError(f'a step is at most {MAX_STEP_TEXT} characters')
        if len(command) > MAX_STEP_COMMAND:
            raise ValueError(f'a step command is at most {MAX_STEP_COMMAND} characters')
        steps.append({'text': brief, 'command': command, 'variables': variables_of(command, variables)})
    if not steps:
        raise ValueError('a runbook needs at least one command block')
    if len(steps) > MAX_STEPS:
        raise ValueError(f'a runbook has at most {MAX_STEPS} steps')
    return {'title': title, 'vars': variables, 'steps': steps}


def serialize(title: str, steps: list[dict]) -> str:
    """The canonical Markdown entity for a title and structured steps [{text, command?, done?, result?}] — the
    inverse of parse() for content (state is not written into the Markdown)."""
    title = re.sub(r'\s+', ' ', str(title or '')).strip()
    lines = ['---', f'type: {RUNBOOK_TYPE}']
    if title:
        lines.append(f'title: {title}')
    lines.append('---')
    for step in steps:
        text = str(step.get('text') or '').strip()
        command = str(step.get('command') or '').strip('\n')
        if text:
            lines.extend(['', text])
        # every step is a code block, even without a command (an empty fence) — parse() counts steps by blocks
        fence = '~~~' if '```' in command else '```'
        lines.extend(['', f'{fence}sh', command, fence])
    return '\n'.join(lines) + '\n'


def state_of(steps: list[dict]) -> list[dict]:
    """Only the state of structured steps, as stored: [{n, done, result}] — content lives in the Markdown."""
    return [
        {'n': index + 1, 'done': bool(step.get('done')), 'result': step.get('result')}
        for index, step in enumerate(steps)
    ]


def merge_state(content: list[dict], state: list[dict] | None) -> list[dict]:
    """Content steps from parse() plus their stored state, aligned by n: [{'text', 'command', 'done', 'result'}].
    State for a step that no longer exists is dropped; a step without state starts undone."""
    by_n = {int(entry.get('n')): entry for entry in (state or []) if entry.get('n')}
    merged = []
    for index, step in enumerate(content):
        entry = by_n.get(index + 1) or {}
        merged.append({'text': step.get('text', ''), 'command': step.get('command', ''),
                       'done': bool(entry.get('done')), 'result': entry.get('result')})
    return merged


def keep_state(old_merged: list[dict], content: list[dict]) -> list[dict]:
    """The stored state after the Markdown changed: a step keeps its done/result when its command is unchanged at
    the same position (old_merged: the steps as merge_state gave them); anything else starts fresh."""
    state = []
    for index, step in enumerate(content):
        prev = old_merged[index] if index < len(old_merged) else None
        if prev and prev.get('command') == step.get('command'):
            state.append({'n': index + 1, 'done': bool(prev.get('done')), 'result': prev.get('result')})
        else:
            state.append({'n': index + 1, 'done': False, 'result': None})
    return state
