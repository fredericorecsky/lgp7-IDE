// Keyboard shortcuts, from the settings (GET /api/shortcuts): [shortcuts] maps actions to 'Alt+M' style
// combinations, [worktree_shortcuts] maps combinations to worktree names (they switch the picker). Letters and
// digits match the physical key (event.code), so Alt+letter works on a Mac. Heard before the editor sees the key;
// ignored while a dialog is open. On X11, AltGr arrives as Ctrl+Alt with the composed character in event.key —
// that is still an Alt combination (the Ctrl is dropped when nothing matches with it).

import { getShortcuts } from './api.js';

const MODIFIERS = [['ctrlKey', 'Ctrl'], ['altKey', 'Alt'], ['shiftKey', 'Shift'], ['metaKey', 'Meta']];

// The pressed combination, in the settings' spelling.
export function pressed(event) {
  const code = event.code;
  let key = event.key;
  if (/^Key[A-Z]$/.test(code)) key = code.slice(3);
  else if (/^Digit[0-9]$/.test(code)) key = code.slice(5);
  else if (key === ' ') key = 'Space';
  const parts = MODIFIERS.filter(([flag]) => event[flag]).map(([, name]) => name);
  return [...parts, key].join('+');
}

// One listener, reading maps that reloadShortcuts() refills, so a change on the Shortcuts page applies at once.
let handlers = {};
let onWorktree = null;
let byCombination = new Map();
let byWorktree = new Map();

async function load() {
  try {
    const { shortcuts = {}, worktree_shortcuts = {} } = await getShortcuts();
    byCombination = new Map(
      Object.entries(shortcuts).filter(([action, combination]) => combination && handlers[action]).map(([action, combination]) => [combination.toLowerCase(), action]),
    );
    byWorktree = new Map(
      Object.entries(worktree_shortcuts).map(([combination, name]) => [combination.toLowerCase(), name]),
    );
    return shortcuts;
  } catch {
    return {};
  }
}

// handlers: {action: run}; onWorktree(name) runs for a [worktree_shortcuts] combination. Answers {action: shortcut}
// as loaded, for showing them.
export async function bindShortcuts(actionHandlers, worktreeHandler) {
  handlers = actionHandlers;
  onWorktree = worktreeHandler;
  window.addEventListener('keydown', (event) => {
    if (document.querySelector('dialog[open]')) return;
    // While typing in a field, the key belongs to the field (the Shortcuts page captures combinations there) —
    // except the terminal's hidden input textarea and the code editor's, where a combination with a hard
    // modifier (Ctrl/Alt/Meta) still runs: the capture-phase preventDefault/stopPropagation below keeps the key
    // from reaching the shell or the text. That is what stops a layout's Alt+letter accent (á) from landing in
    // the code: the browser inserts it only when the keydown was not prevented.
    const field = event.target instanceof Element && event.target.closest('input, select, textarea, [contenteditable]');
    const hard = event.ctrlKey || event.altKey || event.metaKey;
    if (field && !field.classList.contains('xterm-helper-textarea') && !(hard && field.closest('.CodeMirror'))) return;
    let combination = pressed(event).toLowerCase();
    let action = byCombination.get(combination);
    let name = byWorktree.get(combination);
    // AltGr on X11 is Ctrl+Alt: try the same combination without the Ctrl.
    if (!action && !name && event.ctrlKey && event.altKey) {
      combination = combination.replace(/^ctrl\+/, '');
      action = byCombination.get(combination);
      name = name || byWorktree.get(combination);
    }
    if (action) {
      event.preventDefault();
      event.stopPropagation();
      handlers[action]();
      return;
    }
    if (name && onWorktree) {
      event.preventDefault();
      event.stopPropagation();
      onWorktree(name);
    }
  }, true);
  return load();
}

// Read the settings again (after a change on the Shortcuts page): the maps above switch over.
export function reloadShortcuts() {
  return load();
}
