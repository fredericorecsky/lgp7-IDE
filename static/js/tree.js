// The file tree, in one of two views.
// All: every file; folders load when opened, open folders are remembered, changed files carry their mark; a click opens the file.
// Changed: only the changed files (deleted ones included), every folder open; a click opens the diff.
// Fully staged changes show their mark in green, in both views.

import { listFolder } from './api.js';
import { clear, element } from './dom.js';
import { changeTree, marksByPath } from './status.js';

const byName = (a, b) => a.localeCompare(b);

export function createTree(container, { onOpenFile, onOpenDiff, onFoldersChanged }) {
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
    const { entries } = await listFolder(worktree, path);
    clear(into);
    for (const entry of entries) into.append(renderEntry(entry));
  }

  function renderEntry(entry) {
    const twisty = entry.dir ? (expanded.has(entry.path) ? '▾' : '▸') : '';
    const node = item(entry.path, twisty, entry.name, marks.get(entry.path), entry.ignored ? 'ignored' : '');
    if (entry.ignored) node.title = `${entry.path} (ignored by git)`;
    if (!entry.dir) {
      onActivate(node, () => onOpenFile(entry.path));
      return node;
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
    if (expanded.has(entry.path)) renderFolder(entry.path, children);
    return element('div', {}, node, children);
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
    if (view === 'all') {
      await renderFolder('', container);
      return;
    }
    clear(container);
    if (!changes.length) container.append(element('p', { class: 'muted', text: 'No changes.' }));
    else renderChanged(changeTree(changes), '', container);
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
