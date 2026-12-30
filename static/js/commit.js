// The commit box in the empty right side: shown in Changed only when there are changes and every one is staged.
// Cmd/Ctrl+Enter in the message commits too. Hooks may take a while: the button waits, then says how it went.

import { commit, leaveNote } from './api.js';
import { element, isStaged, openModal } from '/static/vendor/lgp7/js/index.js';
import { openNoteEdit } from './note.js';

// A hook's failure can be pages of output: the box only says it failed, the dialog shows the error, and the error
// is also left as an LLM note on the worktree so the model sees it in its queue.
const NOTE_TEXT_LIMIT = 8000;

async function commitFailed(worktree, errorText, commitMessage) {
  const firstLine = commitMessage.trim().split('\n')[0];
  const note = {
    worktree,
    path: '',
    on: 'info',
    from_line: null,
    to_line: null,
    quote: null,
    text: `Commit failed${firstLine ? ` (message: ${firstLine})` : ''}:\n\n${errorText}`,
  };
  if (note.text.length > NOTE_TEXT_LIMIT) note.text = `${note.text.slice(0, NOTE_TEXT_LIMIT)}\n… (truncated; the full error is in the dialog)`;
  let id = null;
  try {
    ({ id } = await leaveNote(note));
  } catch {
    id = null; // the worktree may be at its note limit: the dialog still shows the error
  }
  const answer = await openModal({
    title: 'Commit failed',
    message: id
      ? 'The commit did not go through. The full error is below; it was also left as an LLM note on the worktree, so the model can look at it.'
      : 'The commit did not go through. The full error is below. (No note was left — the worktree is at its note limit.)',
    content: [element('pre', { class: 'note-quote commit-error', text: errorText })],
    buttons: [
      ...(id ? [{ label: 'Edit note', value: 'edit', title: 'Open the LLM note this error was left as' }] : []),
      { label: 'OK', value: 'ok', primary: true },
    ],
    size: 'large',
  });
  if (answer === 'edit' && id) await openNoteEdit({ ...note, id, reply: null });
}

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
      say('Commit failed — the error is in the dialog and was left as an LLM note.', true);
      await commitFailed(worktree(), error.message, message.value);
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
