// A picker: crumbs and a list. Folders step in; with files, a click on a file picks it (onPick(path)),
// and stepping into a folder picks the folder (onPick(folder, true)). The listing comes from
// loadFolder(worktree, path) -> { entries: [{ name, path, dir }] }.

import { clear, element } from '../dom.js';

export function picker(loadFolder, worktree, startFolder, { files = false, onPick = () => {}, onMove = () => {} } = {}) {
  const crumbs = element('nav', { class: 'picker-crumbs', 'aria-label': 'Folder' });
  const list = element('ul', { class: 'folders' });
  let current = startFolder;
  // Each move numbers its listing; a slower, older one that answers late is dropped, so crumbs and list agree.
  let moves = 0;

  function crumb(label, path) {
    const button = element('button', { type: 'button', class: 'picker-crumb', text: label });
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
      ({ entries } = await loadFolder(worktree, path));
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
