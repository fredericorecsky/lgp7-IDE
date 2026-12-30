// The Notes page's table: one row per LLM note — where it is, the note, the model's reply; a click on a row opens
// it (a plain note in its dialog, a runbook as a Markdown page — see runbook.js). A runbook is not expanded here:
// its row shows the title and how many steps are done. Written as a generic table over the design's tokens only, so
// it can move to the vendored design (vendor/lgp7) as a table component later: the markup is the contract, the CSS
// is in app.css under .notes-table.

import { attachCodeblockCopy, element } from '/static/vendor/lgp7/js/index.js';
import { notePlace, replyBlock } from './note.js';

// One line of the note in the list: the summary's preview (the server already collapsed the whitespace);
// the full text is fetched (getNote) only when the note is opened.
export function notePreview(note, limit = 120) {
  const flat = String(note.preview ?? note.text ?? '').replace(/\s+/g, ' ').trim();
  return flat.length > limit ? flat.slice(0, limit) + '…' : flat;
}

// notes: the worktree's notes, oldest first — one line per row. onOpen(note) opens the note in the next ludicrama
// section — a plain note as noteDoc, a runbook as the runbook component. Returns the <table>.
export function notesTable(notes, { onOpen }) {
  const body = element('tbody');
  const table = element('table', { class: 'notes-table' },
    element('thead', {}, element('tr', {},
      element('th', { text: 'where' }),
      element('th', { text: 'note' }),
      element('th', { text: 'reply' }),
    )),
    body);

  if (!notes.length) {
    body.append(element('tr', {}, element('td', { colspan: '3', class: 'muted', text: 'No notes yet.' })));
    return table;
  }

  for (const note of notes) {
    const runbook = Array.isArray(note.steps);
    const type = note.type || 'note';
    const place = element('td', { class: 'place' }, notePlace(note));
    if (type !== 'note') place.append(element('span', { class: 'note-type', text: type }));
    if (type === 'context' && note.state === 'done') place.append(element('span', { class: 'note-type note-done', text: 'done' }));
    const text = runbook
      ? element('span', { class: 'note-title', text: note.title || '(untitled runbook)' },
          element('span', { class: 'muted', text: ` — ${note.steps.filter((s) => s.done).length}/${note.steps.length} done` }))
      : element('span', { class: 'note-preview', text: notePreview(note), title: note.preview ?? note.text });
    const reply = element('td', { class: 'reply', text: note.reply || '—' });
    if (note.reply) reply.title = note.reply;
    const row = element('tr', {},
      place,
      element('td', { class: 'text' }, text),
      reply,
    );
    // stopPropagation: the ludicrama track pans when a peeking section is clicked — a row click opens the note
    // (pans right), it must not also pan back to the list.
    row.addEventListener('click', (event) => { event.stopPropagation(); onOpen(note); });
    body.append(row);
  }
  return table;
}

// One plain note opened as the preview ludicrama section: where it is, the quote, the note in full, the model's
// reply (read-only). No buttons here — the strip's next sections are the editor and the actions. The note and the
// reply render as Markdown (textNode/replyNode: vendored renderMarkdown elements, safe by construction), so code
// blocks get their copy buttons; without them they fall back to plain text.
export function noteDoc(note, { textNode = null, replyNode = null }) {
  const parts = [
    element('p', { class: 'note-place mono muted', text: notePlace(note) }),
  ];
  if (note.quote) parts.push(element('pre', { class: 'note-quote', text: note.quote }));
  if (textNode) parts.push(element('article', { class: 'doc note-doc-body' }, textNode));
  else parts.push(element('p', { class: 'note-text', text: note.text }));
  if (replyNode) parts.push(element('h3', { class: 'note-reply-head', text: "the model's reply" }),
    element('article', { class: 'doc note-reply-body' }, replyNode));
  else {
    const reply = replyBlock(note);
    if (reply) parts.push(reply);
  }
  const doc = element('div', { class: 'note-doc' }, ...parts);
  attachCodeblockCopy(doc);
  return doc;
}
