// Worktree → Shortcuts: the [shortcuts] and [worktree_shortcuts] tables of settings.user.toml as rows, like the
// Appearance page's. Every change is written at once and the keys follow at once (reloadShortcuts); an empty field
// removes the shortcut. A refused change (not a valid combination, unknown action) says why in a notification.

import { element, clear } from './dom.js';
import { getShortcuts, putShortcut, putWorktreeShortcut } from './api.js';
import { toast } from './components/toast.js';
import { reloadShortcuts } from './shortcuts.js';

// A text field committing on change (blur or Enter) through save(next); a refused save restores the old value.
function field(value, placeholder, className, save) {
  const input = element('input', { type: 'text', class: `shortcut-field ${className}`, value: value ?? '', placeholder, spellcheck: 'false' });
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

export function shortcutsView() {
  const actionsBox = element('div', { class: 'shortcut-rows' });
  const worktreesBox = element('div', { class: 'shortcut-rows' });
  const page = element('div', { class: 'pane page shortcuts-page' },
    element('h2', { class: 'label', text: 'Shortcuts' }),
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
    const { shortcuts, actions, worktree_shortcuts: worktreeShortcuts } = answer;
    clear(actionsBox);
    for (const [action, description] of Object.entries(actions)) {
      actionsBox.append(element('label', { class: 'appearance-row shortcut-row', title: description },
        element('span', { text: action }),
        field(shortcuts[action], 'none', 'shortcut-combination', (next) => commit(() => putShortcut(action, next)))));
    }
    clear(worktreesBox);
    for (const [combination, name] of Object.entries(worktreeShortcuts)) {
      const combo = element('input', { type: 'text', class: 'shortcut-field shortcut-combination', value: combination, spellcheck: 'false', 'aria-label': 'combination' });
      const nameField = element('input', { type: 'text', class: 'shortcut-field shortcut-name', value: name, spellcheck: 'false', 'aria-label': 'worktree' });
      const remove = element('button', { type: 'button', class: 'small', text: 'remove' });
      const commitRow = async () => {
        const nextCombination = combo.value.trim();
        const nextName = nameField.value.trim();
        if (nextCombination === combination && nextName === name) return;
        try {
          await commit(() => putWorktreeShortcut(nextCombination, nextCombination ? nextName : '', combination));
        } catch (error) {
          toast('shortcuts', error.message);
          combo.value = combination;
          nameField.value = name;
        }
      };
      combo.addEventListener('change', commitRow);
      nameField.addEventListener('change', commitRow);
      remove.addEventListener('click', () => commit(() => putWorktreeShortcut('', '', combination)).catch((error) => toast('shortcuts', error.message)));
      worktreesBox.append(element('div', { class: 'appearance-row shortcut-row shortcut-pair' }, combo, nameField, remove));
    }
    const addCombo = element('input', { type: 'text', class: 'shortcut-field shortcut-combination', placeholder: 'Alt+P', spellcheck: 'false', 'aria-label': 'new combination' });
    const addName = element('input', { type: 'text', class: 'shortcut-field shortcut-name', placeholder: 'worktree name', spellcheck: 'false', 'aria-label': 'new worktree' });
    const add = element('button', { type: 'button', class: 'small', text: 'add' });
    add.addEventListener('click', () => {
      const combination = addCombo.value.trim();
      const name = addName.value.trim();
      if (!combination || !name) return;
      commit(() => putWorktreeShortcut(combination, name, '')).catch((error) => toast('shortcuts', error.message));
    });
    worktreesBox.append(element('div', { class: 'appearance-row shortcut-row shortcut-pair shortcut-add' }, addCombo, addName, add));
  }

  show();
  return { element: element('div', { class: 'view' }, page), isDirty: () => false, save: async () => true, onShow: show };
}
