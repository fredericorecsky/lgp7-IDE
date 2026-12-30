// The file tree, in one of two views.
// All: every file; folders load when opened (loadFolder), open folders are remembered, changed files carry
// their mark; a click opens the file. Changed: only the changed files (deleted ones included), every folder
// open; a click opens the diff. Fully staged changes show their mark in green, in both views.
//
// Data comes in through the callbacks: loadFolder(worktree, path) -> { entries: [{ name, path, dir, ignored? }] }.

import { clear, element } from '../dom.js';

// Git's two-letter status codes as the one-letter marks the tree shows, and whether a change is fully staged.

export function markFor(code) {
  if (code === '??') return 'U';
  if (code.includes('D')) return 'D';
  if (code.includes('A')) return 'A';
  return 'M';
}

// Staged with nothing left in the working copy: the index column says what changed, the working-copy column is blank.
export const isStaged = (code) => code[0] !== ' ' && code[0] !== '?' && code[1] === ' ';

// path -> { mark, staged } for changed files, and a '•' for every folder that holds one (staged when all of them are).
export function marksByPath(changes) {
  const marks = new Map();
  for (const { code, path } of changes) {
    const staged = isStaged(code);
    marks.set(path, { mark: markFor(code), staged });
    const parts = path.split('/');
    for (let depth = 1; depth < parts.length; depth += 1) {
      const folder = parts.slice(0, depth).join('/');
      const known = marks.get(folder);
      marks.set(folder, { mark: '•', staged: known ? known.staged && staged : staged });
    }
  }
  return marks;
}

// The changed files as nested folders: { folders: Map(name -> node), files: [{ name, path, mark, staged }] }.
export function changeTree(changes) {
  const root = { folders: new Map(), files: [] };
  for (const { code, path } of changes) {
    const parts = path.split('/');
    let node = root;
    for (const name of parts.slice(0, -1)) {
      if (!node.folders.has(name)) node.folders.set(name, { folders: new Map(), files: [] });
      node = node.folders.get(name);
    }
    node.files.push({ name: parts[parts.length - 1], path, mark: markFor(code), staged: isStaged(code) });
  }
  return root;
}

const byName = (a, b) => a.localeCompare(b);

export function createTree(container, { loadFolder, onOpenFile, onOpenDiff, onFoldersChanged }) {
  let worktree = null;
  let expanded = new Set();
  let changes = [];
  let marks = new Map();
  let view = 'all';

  // A change's mark in its git colour, or green once it is fully staged.
  function markNode(info) {
    if (!info) return null;
    const { mark, staged } = info;
    return element('span', {
      class: `mark mark-${mark === '•' ? 'M' : mark}${staged ? ' staged' : ''}`,
      title: staged ? 'staged' : '',
      text: mark,
    });
  }

  function item(path, twisty, name, mark, extraClass = '') {
    return element(
      'div',
      { class: `tree-item ${extraClass}`.trim(), role: 'treeitem', tabindex: '0', title: path },
      element('span', { class: 'twisty', text: twisty }),
      element('span', { class: 'name', text: name }),
      markNode(mark),
    );
  }

  function onActivate(node, action) {
    node.addEventListener('click', action);
    node.addEventListener('keydown', (event) => event.key === 'Enter' && action());
  }

  // All view

  async function renderFolder(path, into) {
    const { entries } = await loadFolder(worktree, path);
    clear(into);
    // ludi-backport: every expanded folder starts loading at once and is awaited, instead of filling in one by one.
    const fills = [];
    for (const entry of entries) {
      const built = renderEntry(entry);
      into.append(built.node);
      if (built.fill) fills.push(built.fill);
    }
    await Promise.all(fills);
  }

  function renderEntry(entry) {
    const twisty = entry.dir ? (expanded.has(entry.path) ? '▾' : '▸') : '';
    const node = item(entry.path, twisty, entry.name, marks.get(entry.path), entry.ignored ? 'ignored' : '');
    if (entry.ignored) node.title = `${entry.path} (ignored)`;
    if (!entry.dir) {
      onActivate(node, () => onOpenFile(entry.path));
      return { node };
    }
    const children = element('div', { class: 'tree-children', role: 'group' });
    onActivate(node, async () => {
      if (expanded.has(entry.path)) {
        expanded.delete(entry.path);
        clear(children);
      } else {
        expanded.add(entry.path);
        await renderFolder(entry.path, children);
      }
      node.querySelector('.twisty').textContent = expanded.has(entry.path) ? '▾' : '▸';
      onFoldersChanged([...expanded]);
    });
    const fill = expanded.has(entry.path) ? renderFolder(entry.path, children) : null;
    return { node: element('div', {}, node, children), fill };
  }

  // Changed view: folders collapse on click, but are not remembered.

  function renderChanged(folder, prefix, into) {
    for (const name of [...folder.folders.keys()].sort(byName)) {
      const path = prefix + name;
      const node = item(path, '▾', name, marks.get(path));
      const children = element('div', { class: 'tree-children', role: 'group' });
      onActivate(node, () => {
        children.hidden = !children.hidden;
        node.querySelector('.twisty').textContent = children.hidden ? '▸' : '▾';
      });
      renderChanged(folder.folders.get(name), `${path}/`, children);
      into.append(element('div', {}, node, children));
    }
    for (const file of [...folder.files].sort((a, b) => byName(a.name, b.name))) {
      const node = item(file.path, '', file.name, marks.get(file.path), file.mark === 'D' ? 'deleted' : '');
      // A new file has nothing to compare with: it opens as the file.
      const isNew = file.mark === 'A' || file.mark === 'U';
      onActivate(node, () => (isNew ? onOpenFile(file.path) : onOpenDiff(file.path)));
      into.append(node);
    }
  }

  async function render() {
    // ludi-backport: build the 'all' tree off the page (every expanded folder awaited), then swap it in with one
    // replaceChildren and restore the scroll.
    const scroll = container.scrollTop;
    if (view === 'all') {
      const off = element('div', {});
      await renderFolder('', off);
      container.replaceChildren(...off.childNodes);
    } else {
      clear(container);
      if (!changes.length) container.append(element('p', { class: 'muted', text: 'No changes.' }));
      else renderChanged(changeTree(changes), '', container);
    }
    container.scrollTop = scroll;
  }

  return {
    async show(newWorktree, openFolders, newChanges) {
      worktree = newWorktree;
      expanded = new Set(openFolders);
      changes = newChanges;
      marks = marksByPath(newChanges);
      await render();
    },
    async setView(newView) {
      view = newView;
      if (worktree) await render();
    },
    view: () => view,
  };
}
