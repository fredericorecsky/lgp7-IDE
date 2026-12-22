"""Appearance: the [appearance] table of the settings, read on every request and written by the UI.

Unlike the other settings it applies without a restart. Writes go to settings.user.toml only, replacing its
[appearance] table and leaving the rest of the file (comments included) as it is. Every value must be one of
CHOICES: the page can only pick, never inject CSS or a theme name.
"""

import json
import threading
import tomllib
from pathlib import Path

from editor.settings import SETTINGS_FILE, USER_SETTINGS_FILE

# CodeMirror themes, any of them for either OS mode: the vendored ones and the editor's own (static/themes.css).
THEMES = [
    'default', 'material-darker', 'solarized light', 'solarized dark', 'hacker', 'borland', 'eclipse', 'idea', 'neat',
    'elegant', 'duotone-light', 'base16-light', 'dracula', 'monokai', 'nord', 'darcula', 'gruvbox-dark',
    'oceanic-next', 'ayu-dark', 'tomorrow-night-eighties', 'ludicrous', 'ludicrous-light',
]
# Skins: the page around the editor (static/skins.css); none is the plain page.
SKINS = ['ludicrous', 'none']
# Vendored (static/fonts.css) or local; a local one not installed falls back to the system monospace.
FONTS = [
    'SF Mono', 'JetBrains Mono', 'IBM Plex Mono', 'Source Code Pro', 'Cascadia Code', 'Ubuntu Mono', 'Fira Code',
    'Menlo', 'Monaco', 'Courier New', 'VT323', 'Selawik',
]
# Light or dark: auto follows the OS.
MODES = ['auto', 'light', 'dark']
CHOICES = {
    'skin': SKINS,
    'mode': MODES,
    # The notification bar (what a shortcut did, what a plugin says).
    'notifications': ['on', 'off'],
    # The notification when the files view switches (all files, changed only).
    'files_notice': ['on', 'off'],
    # Whether a changed file's tab also cycles to the file's info view (with its notes), past the blame.
    'diff_info': ['on', 'off'],
    # Which side of the editor a preview (Markdown) shows on in the split view.
    'preview_side': ['left', 'right'],
    'theme_light': THEMES,
    'theme_dark': THEMES,
    'code_font': FONTS,
    'code_font_size': list(range(10, 21)),
    # The left panel (worktree picker, file tree); System UI is the interface's own font.
    'panel_font': [*FONTS, 'System UI'],
    'panel_font_size': list(range(10, 19)),
}
# How a choice is shown, when not by its value.
LABELS = {
    'default': 'Light (default)',
    'material-darker': 'Gray (default)',
    'solarized light': 'Solarized light',
    'solarized dark': 'Solarized dark',
    'hacker': 'Hacker (green on black)',
    'borland': 'Borland (yellow on blue)',
    'ludicrous': 'Ludicrous Good Phone 7',
    'ludicrous-light': 'Ludicrous Good Phone 7, light',
    'none': 'None (plain)',
    'auto': 'Follow the OS',
    'light': 'Light',
    'dark': 'Dark',
    'on': 'Shown',
    'off': 'Hidden',
    'left': 'Left',
    'right': 'Right',
    'Selawik': 'Selawik (interface)',
    'VT323': 'VT323 (terminal)',
}
DEFAULTS = {
    'skin': 'ludicrous',
    'mode': 'auto',
    'notifications': 'on',
    'files_notice': 'on',
    'diff_info': 'off',
    'preview_side': 'right',
    'theme_light': 'ludicrous-light',
    'theme_dark': 'ludicrous',
    'code_font': 'SF Mono',
    'code_font_size': 13,
    'panel_font': 'Selawik',
    'panel_font_size': 13,
}
_write_lock = threading.Lock()


def _table(path: Path, name: str = 'appearance') -> dict:
    """One table of a settings file ({} when the file or the table is missing)."""
    if not path.exists():
        return {}
    return tomllib.loads(path.read_text(encoding='utf-8')).get(name, {})


def _replace_table(text: str, block: list[str]) -> str:
    """text with its [appearance] table replaced by block (added at the end when missing). The table runs to the
    next table header; blank and comment lines just before that header stay, as they belong to it."""
    lines = text.splitlines()
    start = next((i for i, line in enumerate(lines) if line.strip() == '[appearance]'), None)
    if start is None:
        while lines and not lines[-1].strip():
            lines.pop()
        return '\n'.join(lines + ([''] if lines else []) + block) + '\n'
    end = next((i for i in range(start + 1, len(lines)) if lines[i].lstrip().startswith('[')), len(lines))
    while end > start + 1 and (not lines[end - 1].strip() or lines[end - 1].lstrip().startswith('#')):
        end -= 1
    return '\n'.join(lines[:start] + block + lines[end:]) + '\n'


def read(defaults: Path = SETTINGS_FILE, user: Path = USER_SETTINGS_FILE) -> dict:
    """Every key, from the user file, else the defaults file, else DEFAULTS; a value not in CHOICES is ignored."""
    merged = {**DEFAULTS}
    for source in (_table(defaults), _table(user)):
        merged.update({key: value for key, value in source.items() if key in CHOICES and value in CHOICES[key]})
    return merged


def write(changes: dict, defaults: Path = SETTINGS_FILE, user: Path = USER_SETTINGS_FILE) -> dict:
    """Store changed values in the user file's [appearance] table; answers every value. ValueError on a key or a
    value that is not a choice."""
    for key, value in changes.items():
        if key not in CHOICES or value not in CHOICES[key]:
            raise ValueError(f'appearance: {key} = {value!r} is not a choice')
    with _write_lock:
        values = {**_table(user), **changes}
        block = ['[appearance]'] + [f'{key} = {json.dumps(value)}' for key, value in values.items() if key in CHOICES]
        text = user.read_text(encoding='utf-8') if user.exists() else ''
        user.write_text(_replace_table(text, block), encoding='utf-8')
    return read(defaults, user)
