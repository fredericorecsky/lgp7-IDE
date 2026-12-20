"""Keyboard shortcuts: the [shortcuts] table of the settings, read on every request (no restart needed).

Each action has a default in settings.toml, overridden in settings.user.toml. A shortcut is modifiers and one key
joined by '+': 'Alt+M', 'Ctrl+Shift+K', 'F6'. Letters and digits match the physical key, so Alt+M works on a Mac
keyboard too (where Alt+M types a symbol). A value that is not a valid shortcut, or an empty one, leaves the action
without a shortcut.
"""

import re

from editor.appearance import _table
from editor.settings import SETTINGS_FILE, USER_SETTINGS_FILE

ACTIONS = {
    'mode': 'Switch between regular mode (All files) and change mode (Changed only)',
    'close_tab': 'Close the active tab, as its × does',
    'cycle_tab': 'Cycle the active tab’s views, as a click on it does (Markdown: split, preview, file; diff: diff, edit, blame)',
    'llm_note': 'Leave an LLM note on the selection, the file, or (no tab open) the worktree',
    'stage_close': 'Change mode: stage the active tab’s file, close it, and open the next one to review',
}
DEFAULTS = {'mode': 'Alt+M', 'close_tab': 'Alt+W', 'cycle_tab': 'Alt+T', 'llm_note': 'Alt+N', 'stage_close': 'Alt+A'}
KEY = r'(?:[A-Z0-9]|F(?:[1-9]|1[0-2])|Escape|Enter|Space|Tab|Backspace|Delete|Home|End|PageUp|PageDown|Arrow(?:Up|Down|Left|Right))'
SHORTCUT = re.compile(rf'(?:(?:Ctrl|Alt|Shift|Meta)\+)*{KEY}')


def read(defaults=SETTINGS_FILE, user=USER_SETTINGS_FILE) -> dict:
    """{action: shortcut or ''} for every action."""
    merged = {**DEFAULTS}
    for source in (_shortcuts(defaults), _shortcuts(user)):
        for action, value in source.items():
            if action in ACTIONS and isinstance(value, str):
                merged[action] = value if SHORTCUT.fullmatch(value) else ''
    return merged


def _shortcuts(path) -> dict:
    return _table(path, 'shortcuts')
