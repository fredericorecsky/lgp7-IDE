// Every action in one place: those of the empty right side (no tab open) and those of the selection's context
// menu. Each has a label, when it is available, and what it does; both places show the available ones in this
// order. The commit box stays its own section of the empty side (it needs a message).

import { createFolder, deletePath, listActions, runAction, stageAll, stageTracked } from './api.js';
import { ask } from '/static/vendor/lgp7/js/index.js';
import { element } from '/static/vendor/lgp7/js/index.js';
import { askDelete, askPath } from './pathpicker.js';

// A tracked file with changes not staged yet: what `git add -u` would take; `git add --all` takes new files too.
const unstagedTracked = ({ code }) => code !== '??' && code[1] !== ' ';
const unstaged = ({ code }) => code === '??' || code[1] !== ' ';

// deps: worktree(), lastFolder(), openNewFile(), openTerminal(), refresh(), note() (an LLM note on the active
// tab's selection).
export function createActions(deps) {
  async function newFolder() {
    const path = await askPath(deps.worktree(), deps.lastFolder(), '', 'folder');
    if (!path) return;
    try {
      await createFolder(deps.worktree(), path);
    } catch (error) {
      await ask(`Could not create ${path}: ${error.message}`, [{ label: 'OK', value: 'ok' }]);
      return;
    }
    await deps.refresh();
  }

  async function deleteSomething() {
    const picked = await askDelete(deps.worktree());
    if (!picked) return;
    try {
      await deletePath(deps.worktree(), picked.path, picked.recursive);
    } catch (error) {
      await ask(`Could not delete ${picked.path}: ${error.message}`, [{ label: 'OK', value: 'ok' }]);
    }
    await deps.refresh();
  }

  async function stage(run) {
    try {
      await run(deps.worktree());
    } catch (error) {
      await ask(`Could not stage: ${error.message}`, [{ label: 'OK', value: 'ok' }]);
    }
    await deps.refresh();
  }

  // The empty side; changes: the worktree's git status, view: the tree's ('all' or 'changed'). The file operations
  // first, the Terminal last (it is not about files).
  const screen = [
    { label: 'New file', available: () => true, run: deps.openNewFile },
    { label: 'New folder', available: () => true, run: newFolder },
    {
      label: 'Delete…',
      title: 'A file, or a folder with Recursive on',
      available: (changes, view) => view === 'all',
      run: deleteSomething,
    },
    {
      label: 'Stage tracked changes',
      title: 'git add -u: edits and removals of tracked files; new files stay out',
      available: (changes, view) => view === 'changed' && changes.some(unstagedTracked),
      run: () => stage(stageTracked),
    },
    {
      label: 'Stage all (with new files)',
      title: 'git add --all: edits, removals and new files; ignored files stay out',
      available: (changes, view) => view === 'changed' && changes.some(unstaged),
      run: () => stage(stageAll),
    },
    {
      label: 'Terminal',
      title: 'A shell in the worktree, in a terminal tab (xterm.js; tmux works in it; closing the tab only detaches it)',
      available: () => true,
      run: deps.openTerminal,
    },
  ];

  // The context menu of a selection in an editor or a diff.
  const selection = [{ label: 'LLM note', run: deps.note }];

  return {
    // Draw the empty side's buttons for this git status and tree view.
    renderScreen(container, changes, view) {
      const buttons = screen
        .filter((action) => action.available(changes, view))
        .map((action, index) => {
          const button = element('button', { type: 'button', class: index === 0 ? 'primary' : '', text: action.label });
          if (action.title) button.title = action.title;
          button.addEventListener('click', () => action.run());
          return button;
        });
      container.replaceChildren(...buttons);
    },
    // The selection's menu: the editor's own entries, then the plugins' actions for this file (when the tab edits
    // text). An action's answer replaces the text in the editor: unsaved and undoable, nothing is written.
    async selectionMenu(tab) {
      const entries = selection.map(({ label, run }) => ({ label, run }));
      if (!tab.applyText || !tab.text || (tab.noteOn?.() ?? 'file') !== 'file') return entries;
      let offered = [];
      try {
        ({ actions: offered } = await listActions(deps.worktree(), tab.path));
      } catch {
        return entries;
      }
      const run = async ({ plugin, name, label }) => {
        const picked = tab.selection();
        try {
          const { text } = await runAction(deps.worktree(), tab.path, { plugin, name, text: tab.text(), from_line: picked?.from_line ?? null, to_line: picked?.to_line ?? null });
          if (text === null) await ask(`${label}: nothing to change.`, [{ label: 'OK', value: 'ok' }]);
          else tab.applyText(text);
        } catch (error) {
          await ask(`${label} failed: ${error.message}`, [{ label: 'OK', value: 'ok' }]);
        }
      };
      return offered.length ? [...entries, '-', ...offered.map((action) => ({ label: action.label, run: () => run(action) }))] : entries;
    },
  };
}
