// Worktree → Settings → shortcuts: the [shortcuts] and [worktree_shortcuts] tables of settings.user.toml as rows,
// like the appearance section's. Every change is written at once and the keys follow at once (reloadShortcuts); an
// empty field removes the shortcut. A refused change (not a valid combination, unknown action) says why in a
// notification.

import { element, clear } from '/static/vendor/lgp7/js/index.js';
import { getShortcuts, listWorktrees, putShortcut, putWorktreeShortcut } from './api.js';
import { toast } from '/static/vendor/lgp7/js/index.js';
import { pressed, reloadShortcuts } from './shortcuts.js';

// Canonical spelling of a combination (modifiers in Ctrl,Alt,Shift,Meta order, letter keys uppercased) — the
// same form the server's CHROME_RESERVED table is keyed by.
const MOD_ORDER = ['Ctrl', 'Alt', 'Shift', 'Meta'];
function normalizeCombo(value) {
  const parts = value.split('+').map((s) => s.trim()).filter(Boolean);
  if (!parts.length) return '';
  const key = parts.pop();
  return [...MOD_ORDER.filter((m) => parts.includes(m)), /^[a-z]$/.test(key) ? key.toUpperCase() : key].join('+');
}

// A warning under a combination field when chrome keeps that combination for itself (the page may never see
// the key). reserved: the server's CHROME_RESERVED {combination: reason}.
function attachChromeWarn(input, reserved) {
  const warn = element('p', { class: 'shortcut-warn muted' });
  const show = () => {
    const why = reserved[normalizeCombo(input.value.trim())];
    warn.textContent = why ? `this may be used by chrome too — ${why}` : '';
  };
  input.addEventListener('input', show);
  show();
  return warn;
}

// A combination field also captures the keys: hold a modifier (or press F1-F12) and the pressed combination is
// written in, so the odd spellings never have to be typed. Plain typing still works.
function captureKeys(input) {
  input.addEventListener('keydown', (event) => {
    if (event.key === 'Tab') return;
    const captured = event.ctrlKey || event.altKey || event.metaKey || /^F([1-9]|1[0-2])$/.test(event.key);
    if (!captured) return;
    event.preventDefault();
    input.value = pressed(event);
    input.dispatchEvent(new Event('change'));
  });
}

// A text field committing on change (blur or Enter) through save(next); a refused save restores the old value.
function field(value, placeholder, className, save) {
  const input = element('input', { type: 'text', class: `shortcut-field ${className}`, value: value ?? '', placeholder, spellcheck: 'false' });
  captureKeys(input);
  input.addEventListener('change', async () => {
    const next = input.value.trim();
    if (next === (value ?? '')) return;
    try {
      await save(next);
    } catch (error) {
      toast('shortcuts', error.message);
      input.value = value ?? '';
    }
  });
  return input;
}

// A worktree picker: the checkouts under the current root, to choose from instead of typing the name. A stored name
// that is not listed (the root changed) is still shown, so the row keeps working.
async function worktreePicker(value, ariaLabel, save) {
  let names = [];
  try {
    ({ worktrees: names } = await listWorktrees());
  } catch {
    names = [];
  }
  if (value && !names.includes(value)) names = [value, ...names];
  const select = element('select', { class: 'shortcut-field shortcut-name', 'aria-label': ariaLabel });
  for (const name of names) select.append(element('option', { value: name, text: name }));
  select.value = value;
  select.addEventListener('change', async () => {
    if (select.value === value) return;
    try {
      await save(select.value);
    } catch (error) {
      toast('shortcuts', error.message);
      select.value = value;
    }
  });
  return select;
}

export function shortcutsSection() {
  const actionsBox = element('div', { class: 'shortcut-rows' });
  const worktreesBox = element('div', { class: 'shortcut-rows' });
  const content = element('div', { class: 'settings-section shortcuts-section' },
    element('p', { class: 'shortcut-hint muted', text: 'Saved in settings.user.toml as they change, and the keys follow at once. An empty field removes the shortcut.' }),
    element('h3', { class: 'label shortcut-sub', text: 'actions' }),
    actionsBox,
    element('h3', { class: 'label shortcut-sub', text: 'worktrees' }),
    worktreesBox);

  async function commit(save) {
    await save();
    await reloadShortcuts();
    await show();
  }

  async function show() {
    let answer;
    try {
      answer = await getShortcuts();
    } catch (error) {
      toast('shortcuts', error.message);
      return;
    }
    const { shortcuts, actions, worktree_shortcuts: worktreeShortcuts, chrome_reserved: reserved = {} } = answer;
    clear(actionsBox);
    for (const [action, description] of Object.entries(actions)) {
      const input = field(shortcuts[action], 'none', 'shortcut-combination', (next) => commit(() => putShortcut(action, next)));
      actionsBox.append(element('div', { class: 'shortcut-row-wrap' },
        element('label', { class: 'appearance-row shortcut-row', title: description },
          element('span', { text: action }), input),
        element('p', { class: 'shortcut-desc muted', text: description }),
        attachChromeWarn(input, reserved)));
    }
    clear(worktreesBox);
    for (const [combination, name] of Object.entries(worktreeShortcuts)) {
      const combo = element('input', { type: 'text', class: 'shortcut-field shortcut-combination', value: combination, spellcheck: 'false', 'aria-label': 'combination' });
      captureKeys(combo);
      const comboWarn = attachChromeWarn(combo, reserved);
      const picker = await worktreePicker(name, 'worktree', async (nextName) => {
        await commit(() => putWorktreeShortcut(combination, nextName, combination));
      });
      const remove = element('button', { type: 'button', class: 'small', text: 'remove' });
      const commitCombo = async () => {
        const nextCombination = combo.value.trim();
        if (nextCombination === combination) return;
        try {
          await commit(() => putWorktreeShortcut(nextCombination, nextCombination ? picker.value : '', combination));
        } catch (error) {
          toast('shortcuts', error.message);
          combo.value = combination;
        }
      };
      combo.addEventListener('change', commitCombo);
      remove.addEventListener('click', () => commit(() => putWorktreeShortcut('', '', combination)).catch((error) => toast('shortcuts', error.message)));
      worktreesBox.append(element('div', { class: 'shortcut-row-wrap' },
        element('div', { class: 'appearance-row shortcut-row shortcut-pair' }, combo, picker, remove), comboWarn));
    }
    const addCombo = element('input', { type: 'text', class: 'shortcut-field shortcut-combination', placeholder: 'press keys…', spellcheck: 'false', 'aria-label': 'new combination' });
    captureKeys(addCombo);
    const addWarn = attachChromeWarn(addCombo, reserved);
    const addPicker = await worktreePicker('', 'new worktree', async () => {});
    const add = element('button', { type: 'button', class: 'small', text: 'add' });
    add.addEventListener('click', () => {
      const combination = addCombo.value.trim();
      const name = addPicker.value;
      if (!combination || !name) return;
      commit(() => putWorktreeShortcut(combination, name, '')).catch((error) => toast('shortcuts', error.message));
    });
    worktreesBox.append(element('div', { class: 'shortcut-row-wrap' },
      element('div', { class: 'appearance-row shortcut-row shortcut-pair shortcut-add' }, addCombo, addPicker, add), addWarn));
  }

  show();
  return { element: content, refresh: show };
}
