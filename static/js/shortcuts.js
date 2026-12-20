// Keyboard shortcuts, from the settings ([shortcuts], GET /api/shortcuts): 'Alt+M' style, modifiers then one key.
// Letters and digits match the physical key (event.code), so Alt+letter works on a Mac. Heard before the editor
// sees the key; ignored while a dialog is open.

import { getShortcuts } from './api.js';

const MODIFIERS = [['ctrlKey', 'Ctrl'], ['altKey', 'Alt'], ['shiftKey', 'Shift'], ['metaKey', 'Meta']];

// The pressed combination, in the settings' spelling.
function pressed(event) {
  const code = event.code;
  let key = event.key;
  if (/^Key[A-Z]$/.test(code)) key = code.slice(3);
  else if (/^Digit[0-9]$/.test(code)) key = code.slice(5);
  else if (key === ' ') key = 'Space';
  const parts = MODIFIERS.filter(([flag]) => event[flag]).map(([, name]) => name);
  return [...parts, key].join('+');
}

// handlers: {action: run}. Answers {action: shortcut} as loaded, for showing them.
export async function bindShortcuts(handlers) {
  let shortcuts = {};
  try {
    ({ shortcuts } = await getShortcuts());
  } catch {
    return {};
  }
  const byCombination = new Map(
    Object.entries(shortcuts).filter(([action, combination]) => combination && handlers[action]).map(([action, combination]) => [combination.toLowerCase(), action]),
  );
  window.addEventListener('keydown', (event) => {
    if (document.querySelector('dialog[open]')) return;
    const action = byCombination.get(pressed(event).toLowerCase());
    if (!action) return;
    event.preventDefault();
    event.stopPropagation();
    handlers[action]();
  }, true);
  return shortcuts;
}
