// The commit box in the empty right side: shown in Changed only when there are changes and every one is staged.
// Cmd/Ctrl+Enter in the message commits too. Hooks may take a while: the button waits, then says how it went.

import { commit } from './api.js';
import { isStaged } from './status.js';

export function createCommitBox({ worktree, onCommitted }) {
  const box = document.getElementById('commit-box');
  const count = document.getElementById('commit-count');
  const message = document.getElementById('commit-message');
  const button = document.getElementById('commit');
  const result = document.getElementById('commit-result');

  function say(text, isError = false) {
    result.textContent = text;
    result.classList.toggle('error', isError);
  }

  async function run() {
    if (!message.value.trim()) {
      say('Write a message first.', true);
      message.focus();
      return;
    }
    button.disabled = true;
    say('Committing…');
    try {
      const { commit: hash } = await commit(worktree(), message.value);
      message.value = '';
      say(`Committed ${hash}.`);
      await onCommitted();
    } catch (error) {
      say(error.message, true);
    } finally {
      button.disabled = false;
    }
  }

  button.addEventListener('click', run);
  message.addEventListener('keydown', (event) => {
    if (event.key === 'Enter' && (event.metaKey || event.ctrlKey)) run();
  });

  return {
    show(changes, view) {
      const ready = view === 'changed' && changes.length > 0 && changes.every(({ code }) => isStaged(code));
      box.hidden = !ready;
      count.textContent = ready ? `(${changes.length} staged)` : '';
    },
    // A new worktree: no message or result carried over from the last one.
    reset() {
      message.value = '';
      say('');
    },
  };
}
