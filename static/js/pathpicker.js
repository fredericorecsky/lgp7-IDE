// Pickers over a worktree's folders, as modals: where a new file or folder goes (askPath), and what to delete
// (askDelete). Both browse the same way: a breadcrumb, then the entries of the current folder.

import { listFolder } from './api.js';
import { element, picker, openModal } from '/static/vendor/lgp7/js/index.js';

// Where a new file or folder goes. what: 'file' (the default) or 'folder'. The path inside the worktree, or null.
export async function askPath(worktree, startFolder, initialName = '', what = 'file') {
  const browser = picker(listFolder, worktree, startFolder);
  const placeholder = what === 'folder' ? 'folder name (a/b makes both)' : 'file name (a/b.md makes folders)';
  const name = element('input', { type: 'text', class: 'field', placeholder, 'aria-label': 'Name', spellcheck: 'false' });
  name.value = initialName;
  const answer = await openModal({
    title: what === 'folder' ? 'Create the new folder in' : 'Save the new file in',
    content: [...browser.element, name],
    buttons: [
      { label: 'Cancel', value: 'cancel' },
      { label: what === 'folder' ? 'Create' : 'Save', value: 'ok', primary: true },
    ],
    onOpen: async () => {
      await browser.go(startFolder);
      name.focus();
    },
  });
  const file = name.value.trim().replace(/^\/+/, '');
  if (answer !== 'ok' || !file) return null;
  const folder = browser.current();
  return folder ? `${folder}/${file}` : file;
}

// What to delete, from the worktree's top: a file (a click on it) or the folder on screen, which needs Recursive
// on. {path, folder, recursive}, or null when cancelled. The worktree itself cannot be picked.
export async function askDelete(worktree) {
  const startFolder = '';
  let picked = { path: '', folder: true };
  const shown = element('p', { class: 'modal-where' });
  const recursive = element('input', { type: 'checkbox' });
  const toggle = element('label', { class: 'toggle' }, recursive, ' Recursive: a folder and everything in it');
  let modal = null;

  function update() {
    shown.textContent = picked.path ? `Delete ${picked.path}${picked.folder ? '/' : ''}` : 'Pick a file, or open a folder.';
    toggle.hidden = !picked.folder || !picked.path;
    if (modal) modal.buttons.delete.disabled = !picked.path || (picked.folder && !recursive.checked);
  }

  const browser = picker(listFolder, worktree, startFolder, {
    files: true,
    onPick: (path, folder) => {
      picked = { path, folder };
      update();
    },
  });
  recursive.addEventListener('change', update);
  const answer = await openModal({
    title: 'Delete',
    content: [...browser.element, shown, toggle],
    buttons: [
      { label: 'Cancel', value: 'cancel' },
      { label: 'Delete', value: 'delete', danger: true, disabled: true },
    ],
    onOpen: async (opened) => {
      modal = opened;
      await browser.go(startFolder);
    },
  });
  if (answer !== 'delete') return null;
  return { ...picked, recursive: picked.folder && recursive.checked };
}
