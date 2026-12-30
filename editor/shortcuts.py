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
    'notes': 'Show the Notes page (Worktree → Notes): every LLM note on the worktree as a table',
    'ai': 'Show the Agent CLI page (Worktree → Agent CLI): a client for the agent CLI on the system, one headless run per question',
    'stage_close': 'Change mode: stage the active tab’s file, close it, and open the next one to review',
    'term_wrap': 'Toggle word wrap in the active terminal tab',
    'editor_wrap': 'Toggle word wrap (line wrapping) in the text editors',
    'term_show': 'Attach the worktree’s terminal tab (the one running there, started if it is not)',
    'default_worktree': 'Open the default worktree (the default_worktree setting; toasts when it is not set)',
    'actions': 'Show the action screen: close the worktree’s tabs (a dirty one asks), so the empty side with the actions and the commit box shows',
}
DEFAULTS = {'mode': 'Ctrl+Shift+M', 'close_tab': 'Ctrl+Shift+X', 'cycle_tab': 'Ctrl+Shift+Y', 'llm_note': '', 'notes': 'Ctrl+Shift+H', 'ai': 'Ctrl+Shift+K', 'stage_close': 'Ctrl+Shift+A', 'term_wrap': 'Ctrl+Shift+U', 'editor_wrap': 'Ctrl+Shift+L', 'term_show': 'Ctrl+`', 'default_worktree': 'Ctrl+Shift+1', 'actions': 'Ctrl+Shift+E'}
# Ctrl+Shift+P showed the printer on this machine (Linux/X11): reserved here too — see CHROME_RESERVED.
KEY = r'(?:[A-Z0-9]|`|F(?:[1-9]|1[0-2])|Escape|Enter|Space|Tab|Backspace|Delete|Home|End|PageUp|PageDown|Arrow(?:Up|Down|Left|Right))'
SHORTCUT = re.compile(rf'(?:(?:Ctrl|Alt|Shift|Meta)\+)*{KEY}')

# Combinations Chrome/Chromium keeps for itself (the page never receives the key), WebKit included, with why.
# The defaults above avoid all of them; the Shortcuts page warns when one is chosen anyway.
CHROME_RESERVED = {
    'Ctrl+T': 'chrome: new tab', 'Ctrl+W': 'chrome: close tab', 'Ctrl+N': 'chrome: new window',
    'Ctrl+L': 'chrome: address bar', 'Ctrl+H': 'chrome: history', 'Ctrl+J': 'chrome: downloads',
    'Ctrl+D': 'chrome: bookmark', 'Ctrl+S': 'chrome: save page', 'Ctrl+P': 'chrome: print',
    'Ctrl+O': 'chrome: open file', 'Ctrl+F': 'chrome: find', 'Ctrl+G': 'chrome: find next',
    'Ctrl+Shift+T': 'chrome: reopen closed tab', 'Ctrl+Shift+N': 'chrome: incognito window',
    'Ctrl+Shift+W': 'chrome: close window', 'Ctrl+Shift+Q': 'chrome: quit',
    'Ctrl+Shift+O': 'chrome: bookmark manager', 'Ctrl+Shift+B': 'chrome: bookmarks bar',
    'Ctrl+Shift+D': 'chrome: bookmark all tabs', 'Ctrl+Shift+R': 'chrome: hard reload',
    'Ctrl+Shift+G': 'chrome: find previous', 'Ctrl+Shift+C': 'chrome: devtools (inspect)',
    'Ctrl+Shift+I': 'chrome: devtools', 'Ctrl+Shift+P': 'chrome/OS: print dialog on some machines',
    'Alt+F4': 'the window manager closes the window', 'Alt+Space': "the window manager's window menu",
}
_MOD_ORDER = ('Ctrl', 'Alt', 'Shift', 'Meta')


def normalize(combination: str) -> str:
    """A combination in canonical spelling: modifiers in Ctrl,Alt,Shift,Meta order, then the key (letters
    uppercased) — the same form CHROME_RESERVED is keyed by."""
    parts = [p.strip() for p in combination.split('+') if p.strip()]
    if not parts:
        return ''
    key = parts.pop()
    if len(key) == 1 and key.isalpha():
        key = key.upper()
    canon = {p.capitalize() for p in parts}  # 'ctrl' and 'CTRL' are Ctrl
    return '+'.join([m for m in _MOD_ORDER if m in canon] + [key])


def chrome_reserved(combination: str) -> str | None:
    """Why Chrome/Chromium may never deliver this combination to the page, or None when it looks free.
    Rule-based beyond the table: Ctrl+Alt is AltGr on many Linux layouts and a VT switch on F-keys; Meta is the
    window manager's Super key."""
    norm = normalize(combination)
    if norm in CHROME_RESERVED:
        return CHROME_RESERVED[norm]
    mods = norm.split('+')[:-1]
    if 'Ctrl' in mods and 'Alt' in mods:
        return 'Ctrl+Alt is AltGr on many Linux layouts and switches virtual terminals (Ctrl+Alt+F1…) — the page may never see it'
    if 'Meta' in mods:
        return "the Super/Meta key is usually grabbed by the window manager"
    return None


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


def read_worktree_shortcuts(defaults=SETTINGS_FILE, user=USER_SETTINGS_FILE) -> dict:
    """{combination: worktree name} from the [worktree_shortcuts] table: a key combination that switches the picker
    to the named worktree. An invalid combination, or a value that is not a name, is dropped."""
    found = {}
    for source in (_table(defaults, 'worktree_shortcuts'), _table(user, 'worktree_shortcuts')):
        for combination, name in source.items():
            if isinstance(name, str) and name.strip() and SHORTCUT.fullmatch(combination):
                found[combination] = name
    return found
