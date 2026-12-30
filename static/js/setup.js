// Choosing the worktrees' root: on the first run (no settings.user.toml yet: the question cannot be skipped) and
// from Worktree → Change the root. A dialog with a browser over folders (from the home folder or the current root,
// or a typed path); the server stores the choice in settings.user.toml and searches it.

import { changeRoot, getSetup, saveSetup, setupFolders } from './api.js';
import { openModal } from '/static/vendor/lgp7/js/index.js';
import { clear, element } from '/static/vendor/lgp7/js/index.js';

// The dialog: answers the chosen folder once `save(path)` accepts it, or null when cancelled (cancellable only).
async function chooseFolder({ title, message, start, choose, cancellable, save }) {
  const path = element('input', { type: 'text', class: 'field', 'aria-label': 'Folder', spellcheck: 'false' });
  const list = element('ul', { class: 'folders', 'aria-label': 'Folders' });
  const problem = element('p', { class: 'modal-where', role: 'status' });

  async function go(folder) {
    clear(list);
    problem.textContent = '';
    let answer;
    try {
      answer = await setupFolders(folder);
    } catch (error) {
      problem.textContent = error.message;
      return;
    }
    path.value = answer.path;
    const entry = (text, target) => {
      const item = element('li', { class: 'folder', tabindex: '0', text });
      item.addEventListener('click', () => go(target));
      item.addEventListener('keydown', (event) => event.key === 'Enter' && go(target));
      return item;
    };
    if (answer.parent) list.append(entry('..', answer.parent));
    for (const found of answer.folders) list.append(entry(found.name, found.path));
    if (!answer.folders.length) list.append(element('li', { class: 'muted', text: 'No folders here.' }));
  }

  // Enter in the path goes to that folder; choosing is the button's job (the dialog would take Enter as it).
  path.addEventListener('keydown', (event) => {
    if (event.key !== 'Enter') return;
    event.preventDefault();
    event.stopPropagation();
    go(path.value);
  });
  const buttons = [...(cancellable ? [{ label: 'Cancel', value: 'cancel' }] : []), { label: choose, value: 'ok', primary: true }];
  for (;;) {
    const answer = await openModal({ title, message, content: [path, list, problem], buttons, size: 'large', onOpen: () => go(start) });
    if (answer !== 'ok') {
      if (cancellable) return null;
      continue;
    }
    try {
      await save(path.value);
      return path.value;
    } catch (error) {
      start = path.value;
      await openModal({ message: `Could not use ${path.value}: ${error.message}`, buttons: [{ label: 'OK', value: 'ok', primary: true }] });
    }
  }
}

// Resolves once settings.user.toml exists (at once when it already does).
export async function ensureSetup() {
  const { configured, home } = await getSetup();
  if (configured) return;
  await chooseFolder({
    title: 'Welcome',
    message: 'No settings yet. Choose the folder that holds your git checkouts: each one below it becomes a worktree. '
      + 'The choice is kept in settings.user.toml, next to the editor; Worktree → Change the root changes it later.',
    start: home,
    choose: 'Use this folder',
    cancellable: false,
    save: saveSetup,
  });
}

// Worktree → Change the root: true when it changed (the page then starts over on the new worktrees).
export async function askNewRoot() {
  const { root, home } = await getSetup();
  const chosen = await chooseFolder({
    title: 'Change the root',
    message: `The worktrees are the git checkouts below ${root ?? home}. Choose another folder to search instead; `
      + 'it is kept in settings.user.toml.',
    start: root ?? home,
    choose: 'Use this folder',
    cancellable: true,
    save: changeRoot,
  });
  return chosen !== null;
}
