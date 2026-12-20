// What the page remembers in this browser: the last worktree, the tree's view, and per worktree its open
// folders and tabs.
// Storage can be missing (private window, cleared data): every read and write survives that.

const PREFIX = 'editor:';

function read(key, fallback) {
  try {
    const raw = localStorage.getItem(PREFIX + key);
    return raw === null ? fallback : JSON.parse(raw);
  } catch {
    return fallback;
  }
}

function write(key, value) {
  try {
    localStorage.setItem(PREFIX + key, JSON.stringify(value));
  } catch {
    // Not remembered this time; the page works the same.
  }
}

export const lastWorktree = () => read('worktree', null);
export const rememberWorktree = (worktree) => write('worktree', worktree);

export const treeView = () => read('tree-view', 'all');
export const rememberTreeView = (view) => write('tree-view', view);

export const worktreeState = (worktree) => read(`state:${worktree}`, { expanded: [], tabs: [], active: null });
export const rememberWorktreeState = (worktree, state) => write(`state:${worktree}`, state);
