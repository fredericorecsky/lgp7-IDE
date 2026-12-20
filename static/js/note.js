// LLM note: a remark for whatever LLM is connected over MCP, left on the server, on the selected lines of a file,
// a whole file, or the worktree. New notes come from the selection menu and the information panel; a note left can
// be edited or deleted from the panel. Cmd/Ctrl+Enter in the text saves.

import { deleteNote, editNote, leaveNote } from './api.js';
import { openModal } from './components/modal.js';
import { element } from './dom.js';

// The note's text field, with what it is about above it; Cmd/Ctrl+Enter presses Save.
async function noteModal({ where, quote, initial = '', buttons }) {
  const text = element('textarea', { class: 'field', rows: '6', placeholder: 'What about it? (Cmd/Ctrl+Enter)', 'aria-label': 'Note' });
  text.value = initial;
  const content = [element('p', { class: 'modal-where', text: where })];
  if (quote) content.push(element('pre', { class: 'note-quote', text: quote }));
  content.push(text);
  const answer = await openModal({
    title: 'LLM note',
    content,
    buttons,
    size: 'large',
    onOpen: (modal) => {
      text.focus();
      text.addEventListener('keydown', (event) => {
        if (event.key === 'Enter' && (event.metaKey || event.ctrlKey)) modal.close('ok');
      });
    },
  });
  return { answer, text: text.value.trim() };
}

// Where a note points, as shown: path:lines, the file, or the worktree.
export function notePlace(note) {
  if (!note.path) return 'the worktree';
  const lines = note.from_line ? `:${note.from_line}-${note.to_line}` : '';
  return `${note.path}${lines}${note.on === 'diff' ? ' (diff)' : note.on === 'info' ? ' (info)' : ''}`;
}

export function createNotes({ worktree, activeTab }) {
  // On the active tab's selection (or its whole file); onWorktree: on the worktree itself. True once left.
  async function add({ onWorktree = false } = {}) {
    const tab = onWorktree ? null : activeTab();
    if (!onWorktree && !tab?.path) return false;
    const selection = tab?.selection?.() ?? null;
    const note = {
      worktree: worktree(),
      path: tab?.path ?? '',
      on: tab?.noteOn?.() ?? 'file',
      from_line: selection?.from_line ?? null,
      to_line: selection?.to_line ?? null,
      quote: selection?.text ?? null,
    };
    const { answer, text } = await noteModal({
      where: notePlace(note),
      quote: note.quote,
      buttons: [
        { label: 'Cancel', value: 'cancel' },
        { label: 'Leave note', value: 'ok', primary: true },
      ],
    });
    if (answer !== 'ok' || !text) return false;
    await leaveNote({ ...note, text });
    return true;
  }

  // Edit or delete a note left before. True when it changed.
  async function edit(note) {
    const { answer, text } = await noteModal({
      where: notePlace(note),
      quote: note.quote,
      initial: note.text,
      buttons: [
        { label: 'Cancel', value: 'cancel' },
        { label: 'Delete', value: 'delete', danger: true },
        { label: 'Save', value: 'ok', primary: true },
      ],
    });
    if (answer === 'delete') await deleteNote(note.id);
    else if (answer === 'ok' && text && text !== note.text) await editNote(note.id, text);
    else return false;
    return true;
  }

  return { add, edit };
}
