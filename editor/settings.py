"""The editor's settings: settings.toml (the commented defaults, in git) overridden by settings.user.toml.

The user file is git-ignored and overrides key by key; tables ([plugins], [plugins.<name>]) merge the same way.
Without it the editor is on its first run: the page asks for a folder and first_run_settings() writes the file.
The worktrees' root is the first of `roots` (a list, for more to come), else `root`. The host is not a setting:
the server only ever listens on 127.0.0.1.
"""

import json
import os
import secrets
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
SETTINGS_FILE = PROJECT_DIR / 'settings.toml'
USER_SETTINGS_FILE = PROJECT_DIR / 'settings.user.toml'
# The bearer token MCP clients send; made once, readable by the owner only, never in git.
MCP_TOKEN_FILE = PROJECT_DIR / '.mcp-token'
HOST = '127.0.0.1'


@dataclass(frozen=True)
class Settings:
    root: Path
    max_depth: int
    exclude: frozenset[str]
    directories: tuple[str, ...]  # plain folders under the root, listed with the checkouts
    port: int
    max_text_bytes: int
    plugins: tuple[str, ...] = ()  # enabled plugins, in order
    hook_timeout_sec: float = 10
    plugin_settings: dict[str, dict] = field(default_factory=dict)  # [plugins.<name>] tables
    agent_cli: str = 'auto'  # harness binary for Worktree → Agent CLI ('auto': first of vibe, claude on PATH)
    agent_cli_paths: tuple[str, ...] = ()  # extra harness binaries for the Agent CLI dropdown (full paths)
    default_worktree: str = ''  # the worktree selected when the editor opens unpinned (name or absolute path)
    worktree_settings: dict[str, dict] = field(default_factory=dict)  # [worktrees.<name>] tables (harness_cwd)
    agent_name: str = 'agent'  # the name the Agent CLI chat shows for the agent's messages (read live)
    agent_enabled: bool = True  # the /api/agent/* endpoints
    agent_timeout_sec: float = 900.0  # one headless run: 15 minutes
    agent_max_turns: int = 20  # passed to the CLI
    agent_max_price: float = 2.0  # passed to the CLI, dollars
    agent_permission: str = 'edits'  # headless runs: "edits" (safe default), "ask" (yes/no modal per prompt), "all"
    agent_model: str = ''  # model passed to the CLI; "" = the CLI's default


def merge(base: dict, override: dict) -> dict:
    """base with override on top: tables merge, any other value replaces."""
    merged = dict(base)
    for key, value in override.items():
        merged[key] = merge(merged[key], value) if isinstance(value, dict) and isinstance(merged.get(key), dict) else value
    return merged


def load_settings(defaults: Path = SETTINGS_FILE, user: Path = USER_SETTINGS_FILE) -> Settings:
    """Read the settings; a missing key or a root that is not a folder stops the editor."""
    raw = tomllib.loads(defaults.read_text(encoding='utf-8'))
    if user.exists():
        raw = merge(raw, tomllib.loads(user.read_text(encoding='utf-8')))
    root = Path((raw.get('roots') or [raw['root']])[0]).expanduser().resolve()
    if not root.is_dir():
        raise SystemExit(f'settings: root {root} is not a folder')
    plugins = raw.get('plugins', {})
    return Settings(
        root=root,
        max_depth=int(raw['max_depth']),
        exclude=frozenset(raw['exclude']),
        directories=tuple(raw['directories']),
        port=int(raw['port']),
        max_text_bytes=int(raw['max_text_bytes']),
        plugins=tuple(plugins.get('enabled', ())),
        hook_timeout_sec=float(plugins.get('hook_timeout_sec', 10)),
        plugin_settings={name: value for name, value in plugins.items() if isinstance(value, dict)},
        agent_cli=str(raw.get('agent_cli', 'auto')),
        agent_cli_paths=tuple(str(p) for p in raw.get('agent_cli_paths', ())),
        default_worktree=str(raw.get('default_worktree', '')),
        worktree_settings={name: value for name, value in raw.get('worktrees', {}).items() if isinstance(value, dict)},
        agent_name=str(raw.get('agent_name', 'agent')),
        agent_enabled=bool(raw.get('agent_enabled', True)),
        agent_timeout_sec=float(raw.get('agent_timeout_sec', 900.0)),
        agent_max_turns=int(raw.get('agent_max_turns', 20)),
        agent_max_price=float(raw.get('agent_max_price', 2.0)),
        agent_permission=str(raw.get('agent_permission', 'edits')),
        agent_model=str(raw.get('agent_model', '')),
    )


def configured(user: Path | None = None) -> bool:
    """Whether settings.user.toml exists: without it the editor is on its first run."""
    return (user or USER_SETTINGS_FILE).exists()


def first_run_settings(root: Path, user: Path | None = None) -> None:
    """Write settings.user.toml with the chosen folder as the worktrees' root; refused (FileExistsError) when the
    file exists, so nothing of the user's is ever overwritten."""
    text = (
        '# Local settings (git-ignored), first written by the editor\'s setup. Every key of settings.toml can be\n'
        '# set here; this file overrides it key by key.\n\n'
        '# Folders whose git checkouts become the worktrees (the first one is used).\n'
        f'roots = [{json.dumps(str(root))}]\n'
    )
    with (user or USER_SETTINGS_FILE).open('x', encoding='utf-8') as stream:
        stream.write(text)


def write_root(root: Path, user: Path | None = None) -> None:
    """Make `root` the first of `roots` in settings.user.toml (the others kept after it), replacing the top-level
    `roots` or `root` key, a list over several lines too; the rest of the file, comments included, stays as it is."""
    user = user or USER_SETTINGS_FILE
    text = user.read_text(encoding='utf-8') if user.exists() else ''
    raw = tomllib.loads(text) if text else {}
    others = [str(entry) for entry in (raw.get('roots') or ([raw['root']] if 'root' in raw else [])) if str(entry) != str(root)]
    line = f'roots = {json.dumps([str(root), *others])}'
    lines = text.splitlines()
    tables = next((i for i, entry in enumerate(lines) if entry.lstrip().startswith('[') and '=' not in entry and entry.strip().endswith(']')), len(lines))
    key = next((i for i in range(tables) if lines[i].split('=')[0].strip() in ('roots', 'root')), None)
    if key is None:
        lines.insert(tables, line)
        if tables < len(lines) - 1:
            lines.insert(tables + 1, '')
    else:
        last = key
        if '[' in lines[key].split('=', 1)[1] and ']' not in lines[key].split('=', 1)[1]:
            last = next((i for i in range(key + 1, len(lines)) if ']' in lines[i]), key)
        lines[key:last + 1] = [line]
    user.write_text('\n'.join(lines) + '\n', encoding='utf-8')


def read_scalar(name: str, default=None, defaults: Path | None = None, user: Path | None = None):
    """One top-level scalar, the user file over the defaults file, read per call — changing it needs no restart."""
    defaults = SETTINGS_FILE if defaults is None else defaults
    user = USER_SETTINGS_FILE if user is None else user
    for source in (user, defaults):
        if source.exists():
            value = tomllib.loads(source.read_text(encoding='utf-8')).get(name)
            if value is not None:
                return value
    return default


def read_worktree_table(name: str, defaults: Path | None = None, user: Path | None = None) -> dict:
    """The [worktrees."<name>"] table, the user file's over the defaults file's, read per call."""
    defaults = SETTINGS_FILE if defaults is None else defaults
    user = USER_SETTINGS_FILE if user is None else user
    merged: dict = {}
    for source in (defaults, user):
        if source.exists():
            table = tomllib.loads(source.read_text(encoding='utf-8')).get('worktrees', {})
            if isinstance(table, dict) and isinstance(table.get(name), dict):
                merged.update(table[name])
    return merged


def write_scalar(key: str, value, user: Path | None = None) -> None:
    """Set one top-level scalar key in settings.user.toml, replacing that one key's line; the rest of the
    file, comments included, stays as it is."""
    user = user or USER_SETTINGS_FILE
    line = f'{key} = {json.dumps(value)}'
    lines = user.read_text(encoding='utf-8').splitlines() if user.exists() else []
    tables = next((i for i, entry in enumerate(lines) if entry.lstrip().startswith('[') and '=' not in entry and entry.strip().endswith(']')), len(lines))
    key_line = next((i for i in range(tables) if lines[i].split('=')[0].strip() == key), None)
    if key_line is None:
        lines.insert(tables, line)
        if tables < len(lines) - 1:
            lines.insert(tables + 1, '')
    else:
        lines[key_line] = line
    user.write_text('\n'.join(lines) + '\n', encoding='utf-8')


def write_agent_cli(value: str, user: Path | None = None) -> None:
    """Set the top-level `agent_cli` key in settings.user.toml."""
    write_scalar('agent_cli', value, user)


def write_worktree_key(worktree: str, key: str, value, user: Path | None = None) -> None:
    """Set one key of the [worktrees."<worktree>"] table in settings.user.toml, adding the table at the end when
    missing; the rest of the file, comments included, stays as it is."""
    user = user or USER_SETTINGS_FILE
    header = f'[worktrees.{json.dumps(worktree)}]'
    line = f'{key} = {json.dumps(value)}'
    lines = user.read_text(encoding='utf-8').splitlines() if user.exists() else []
    start = next((i for i, entry in enumerate(lines) if entry.strip() == header), None)
    if start is None:
        while lines and not lines[-1].strip():
            lines.pop()
        lines += ([''] if lines else []) + [header, line]
    else:
        end = next((i for i in range(start + 1, len(lines)) if lines[i].lstrip().startswith('[') and '=' not in lines[i] and lines[i].strip().endswith(']')), len(lines))
        key_line = next((i for i in range(start + 1, end) if lines[i].split('=')[0].strip() == key), None)
        if key_line is None:
            lines.insert(start + 1, line)
        else:
            lines[key_line] = line
    user.write_text('\n'.join(lines) + '\n', encoding='utf-8')


def write_plugins_enabled(names: list[str], user: Path | None = None) -> None:
    """Store the enabled plugins as [plugins] enabled in settings.user.toml, replacing that key only (a list over
    several lines too); the rest of the file, comments included, stays as it is."""
    user = user or USER_SETTINGS_FILE
    line = f'enabled = {json.dumps(list(names))}'
    lines = user.read_text(encoding='utf-8').splitlines() if user.exists() else []
    start = next((i for i, text in enumerate(lines) if text.strip() == '[plugins]'), None)
    if start is None:
        while lines and not lines[-1].strip():
            lines.pop()
        lines += ([''] if lines else []) + ['[plugins]', line]
    else:
        end = next((i for i in range(start + 1, len(lines)) if lines[i].lstrip().startswith('[') and not lines[i].lstrip().startswith('[[')
                    and lines[i].strip().endswith(']') and '=' not in lines[i]), len(lines))
        key = next((i for i in range(start + 1, end) if lines[i].split('=')[0].strip() == 'enabled'), None)
        if key is None:
            lines.insert(start + 1, line)
        else:
            last = key
            if '[' in lines[key] and ']' not in lines[key].split('=', 1)[1]:
                last = next((i for i in range(key + 1, end) if ']' in lines[i]), key)
            lines[key:last + 1] = [line]
    user.write_text('\n'.join(lines) + '\n', encoding='utf-8')


def _table_span(lines: list[str], table: str) -> tuple[int, int] | None:
    """The [table] block in a settings file's lines: (header line, line before the next table header), or None."""
    start = next((i for i, text in enumerate(lines) if text.strip() == f'[{table}]'), None)
    if start is None:
        return None
    end = next((i for i in range(start + 1, len(lines))
                if lines[i].lstrip().startswith('[') and lines[i].strip().endswith(']') and '=' not in lines[i]), len(lines))
    return start, end


def write_table_key(table: str, key: str, value: str | None, user: Path | None = None) -> None:
    """Set one key of a table in settings.user.toml; value is the rendered right-hand side (e.g. json.dumps('Alt+M')),
    None removes the key. Quoted and unquoted existing keys are found; a list value spanning lines goes with its key.
    Other keys and comments stay as they are; the table is appended at the end when missing."""
    user = user or USER_SETTINGS_FILE
    text = user.read_text(encoding='utf-8') if user.exists() else ''
    lines = text.splitlines()
    span = _table_span(lines, table)
    if span is None:
        while lines and not lines[-1].strip():
            lines.pop()
        lines += ([''] if lines else []) + [f'[{table}]']
        if value is not None:
            lines.append(f'{json.dumps(key)} = {value}')
        user.write_text('\n'.join(lines) + '\n', encoding='utf-8')
        return
    start, end = span
    wanted = (key, json.dumps(key))
    key_line = next((i for i in range(start + 1, end) if lines[i].split('=')[0].strip() in wanted), None)
    if value is None:
        if key_line is not None:
            last = key_line
            if '[' in lines[key_line] and ']' not in lines[key_line].split('=', 1)[1]:
                last = next((i for i in range(key_line + 1, end) if ']' in lines[i]), key_line)
            del lines[key_line:last + 1]
    elif key_line is None:
        lines.insert(start + 1, f'{json.dumps(key)} = {value}')
    else:
        lines[key_line] = f'{json.dumps(key)} = {value}'
    user.write_text('\n'.join(lines) + '\n', encoding='utf-8')


def mcp_token() -> str:
    """The MCP token, made on first use. A client registers it once, so it outlives restarts."""
    if not MCP_TOKEN_FILE.exists():
        descriptor = os.open(MCP_TOKEN_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, 'w') as stream:
            stream.write(secrets.token_urlsafe(32))
    return MCP_TOKEN_FILE.read_text().strip()
