// Pickers over a worktree's folders, as modals: where a new file or folder goes (askPath), and what to delete
// (askDelete). Both browse the same way: a breadcrumb, then the entries of the current folder.

import { listFolder } from './api.js';
import { openModal } from './components/modal.js';
import { clear, element } from './dom.js';

// A folder browser: crumbs and a list. Folders step in; with files, a click on a file picks it (onPick(path)),
// and stepping into a folder picks the folder (onPick(folder, true)).
function folderBrowser(worktree, startFolder, { files = false, onPick = () => {}, onMove = () => {} } = {}) {
  const crumbs = element('nav', { class: 'crumbs', 'aria-label': 'Folder' });
  const list = element('ul', { class: 'folders' });
  let current = startFolder;
  // Each move numbers its listing; a slower, older one that answers late is dropped, so crumbs and list agree.
  let moves = 0;

  function crumb(label, path) {
    const button = element('button', { type: 'button', class: 'crumb', text: label });
    button.addEventListener('click', () => go(path));
    return button;
  }

  function entry(text, className, onChoose) {
    const item = element('li', { class: className, tabindex: '0', text });
    item.addEventListener('click', () => onChoose(item));
    item.addEventListener('keydown', (event) => {
      if (event.key !== 'Enter') return;
      event.preventDefault();
      onChoose(item);
    });
    return item;
  }

  async function go(path) {
    const move = ++moves;
    current = path;
    clear(crumbs);
    crumbs.append(crumb(worktree, ''));
    const parts = path ? path.split('/') : [];
    parts.forEach((part, index) => {
      crumbs.append(element('span', { class: 'muted', text: '/' }), crumb(part, parts.slice(0, index + 1).join('/')));
    });
    clear(list);
    onPick(path, true);
    onMove(path);
    let entries = [];
    try {
      ({ entries } = await listFolder(worktree, path));
    } catch (error) {
      if (move === moves) list.append(element('li', { class: 'muted', text: error.message }));
      return;
    }
    if (move !== moves) return;
    if (path) list.append(entry('..', 'folder', () => go(path.split('/').slice(0, -1).join('/'))));
    for (const found of entries) {
      if (found.dir) list.append(entry(`${found.name}/`, 'folder', () => go(found.path)));
      else if (files) {
        list.append(entry(found.name, 'file', (item) => {
          for (const other of list.querySelectorAll('.picked')) other.classList.remove('picked');
          item.classList.add('picked');
          onPick(found.path, false);
        }));
      }
    }
    if (list.children.length === (path ? 1 : 0)) list.append(element('li', { class: 'muted', text: files ? 'Empty folder.' : 'No folders here.' }));
  }

  return { element: [crumbs, list], go, current: () => current };
}

// Where a new file or folder goes. what: 'file' (the default) or 'folder'. The path inside the worktree, or null.
export async function askPath(worktree, startFolder, initialName = '', what = 'file') {
  const browser = folderBrowser(worktree, startFolder);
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

  const browser = folderBrowser(worktree, startFolder, {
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
