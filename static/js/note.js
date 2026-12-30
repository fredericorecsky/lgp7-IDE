// LLM note: a remark for whatever LLM is connected over MCP, left on the server, on the selected lines of a file,
// a whole file, or the worktree. New notes come from the selection menu and the information panel; a note left can
// be edited or deleted from the panel. Cmd/Ctrl+Enter in the text saves.

import { deleteNote, editNote, getNote, leaveNote, listNotes } from './api.js';
import { openModal } from '/static/vendor/lgp7/js/index.js';
import { element } from '/static/vendor/lgp7/js/index.js';
import { stepsToMarkdown } from './runbook.js';

// The note's fields, with what it is about above; Cmd/Ctrl+Enter presses Save. A note on a file says where
// as a link: a click opens that file's tab and closes this modal. A runbook note edits its Markdown entity
// (frontmatter type: ops.runbook — one fenced code block per step, the paragraph before it what the command does).
async function noteModal({ where, path = '', on = 'file', quote, initial = '', buttons, group = null }) {
  const text = element('textarea', { class: 'field', rows: '6', placeholder: 'What about it? (Cmd/Ctrl+Enter)', 'aria-label': 'Note' });
  text.value = initial;
  const head = path
    ? element('a', { class: 'modal-where note-file', href: '#', text: where, title: `Open ${path}` })
    : element('p', { class: 'modal-where', text: where });
  const content = [head];
  if (quote) content.push(element('pre', { class: 'note-quote', text: quote }));
  let main = text;
  if (group) {
    // The runbook as its Markdown entity — edit it as Markdown; the server re-parses it.
    main = element('textarea', {
      class: 'field', rows: '14', 'aria-label': 'Runbook Markdown',
      placeholder: '---\ntype: ops.runbook\ntitle: …\n---\n\nWhat the command does\n```sh\nthe command\n```',
    });
    main.value = group.text?.trim() ? group.text : stepsToMarkdown(group.title, group.steps);
    content.push(main);
  } else {
    content.push(text);
  }
  let modal = null;
  const answer = await openModal({
    title: 'LLM note',
    content,
    buttons,
    size: 'large',
    onOpen: (m) => {
      modal = m;
      if (path) head.addEventListener('click', (event) => {
        event.preventDefault();
        modal.close('cancel');
        noteOpener?.(path, on);
      });
      main.focus();
      main.addEventListener('keydown', (event) => {
        if (event.key === 'Enter' && (event.metaKey || event.ctrlKey)) modal.close('ok');
      });
    },
  });
  return { answer, text: main.value.trim() };
}

// Where a note points, as shown: its id (the same the MCP tools take), then path:lines, the file, or the worktree.
export function notePlace(note) {
  const place = !note.path ? 'the worktree'
    : `${note.path}${note.from_line ? `:${note.from_line}-${note.to_line}` : ''}${note.on === 'diff' ? ' (diff)' : note.on === 'info' ? ' (info)' : ''}`;
  return `#${note.id} ${place}`;
}

export function createNotes({ worktree, activeTab }) {
  // On the active tab's selection (or its whole file); onWorktree: on the worktree itself; from: an explicit
  // source, a Markdown preview's selection ({worktree?, path, quote} — no lines: the server anchors the quote to
  // the file's lines). True once left.
  async function add({ onWorktree = false, from = null } = {}) {
    let note;
    if (from) {
      if (!from.path) return false;
      note = { worktree: from.worktree || worktree(), path: from.path, on: 'file', from_line: null, to_line: null, quote: from.quote ?? null };
    } else {
      const tab = onWorktree ? null : activeTab();
      if (!onWorktree && !tab?.path) return false;
      const selection = tab?.selection?.() ?? null;
      note = {
        worktree: worktree(),
        path: tab?.path ?? '',
        on: tab?.noteOn?.() ?? 'file',
        from_line: selection?.from_line ?? null,
        to_line: selection?.to_line ?? null,
        quote: selection?.text ?? null,
      };
    }
    const { answer, text } = await noteModal({
      where: notePlace(note),
      path: note.path,
      on: note.on,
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

  // Edit or delete a note left before. True when it changed. A runbook edits its Markdown entity.
  async function edit(note) {
    note = await getNote(note.id).catch(() => note);  // the list carries summaries; the modal needs the full text
    const isRunbook = note.type === 'runbook' || Array.isArray(note.steps);
    const { answer, text } = await noteModal({
      where: notePlace(note),
      path: note.path,
      on: note.on,
      quote: note.quote,
      initial: note.text,
      group: isRunbook ? note : null,
      buttons: [
        { label: 'Cancel', value: 'cancel' },
        { label: 'Done', value: 'done', title: 'Done with this note — clear it (a runbook clears whole)' },
        { label: 'Delete', value: 'delete', danger: true },
        { label: 'Save', value: 'ok', primary: true },
      ],
    });
    if (answer === 'delete' || answer === 'done') {
      await deleteNote(note.id);
      return true;
    }
    if (answer !== 'ok') return false;
    if (text && text !== note.text) {
      await editNote(note.id, { text });
      return true;
    }
    return false;
  }

  return { add, edit };
}

// app.js registers its notes.edit here, so a note widget's Edit button opens the same modal as the info panel's.
let noteEditor = null;
export function registerNoteEditor(fn) {
  noteEditor = fn;
}

// app.js registers what a note modal's file link opens (the file's tab, or the diff's for a diff note).
let noteOpener = null;
export function registerNoteOpener(fn) {
  noteOpener = fn;
}

// Open the note's edit/delete modal from anywhere (a note widget, the file info's notes) — app.js registered it.
export function openNoteEdit(note) {
  return noteEditor?.(note);
}

// The "Done" button: the note leaves the view and the queue — the same clear path MCP's clear_notes uses after
// processing. onDone runs after (a list re-renders, the widget refreshes).
export function doneButton(note, onDone) {
  const button = element('button', { class: 'small', type: 'button', text: 'Done', title: 'Done with this note — clear it' });
  button.addEventListener('click', async () => {
    await deleteNote(note.id);
    await onDone?.();
  });
  return button;
}

// The model's reply on a note, shown read-only (the user cannot edit it).
export function replyBlock(note) {
  return note.reply ? element('p', { class: 'note-reply', title: "The model's reply (read-only)", text: note.reply }) : null;
}

export const NOTES_GUTTER = 'CodeMirror-notes';

// Gutter balls on a file's noted lines in its CodeMirror editor, with a faint line tint; clicking a ball opens the
// note inline as a line widget (click again to close it). refresh() re-reads the worktree's notes — called when the
// editor opens, after a disk reload, and on the server's 'notes' command. Notes without lines (whole file, worktree)
// get no ball.
export function noteMarks(editor, worktree, path) {
  let byLine = new Map(); // 0-based line -> {notes: [], tint: handle}
  let widgets = new Map(); // note.id -> {handle: CodeMirror line widget, node: its DOM element}

  // Line widgets sit in CodeMirror's sizer, which is as wide as the longest code line — in a split view (or with
  // long lines) that is wider than the visible editor, and the widget's buttons would render out of sight. Pin each
  // widget to the visible width instead.
  function sizeWidgets() {
    const width = editor.getWrapperElement().clientWidth;
    for (const { node } of widgets.values()) node.style.width = Math.max(width - 2, 80) + 'px';
  }
  editor.on('refresh', sizeWidgets);

  function clearMarks() {
    for (const [line, entry] of byLine) {
      editor.setGutterMarker(line, NOTES_GUTTER, null);
      if (entry.tint) editor.removeLineClass(entry.tint, 'background', 'note-line');
    }
    byLine = new Map();
  }

  async function refresh() {
    let notes;
    try {
      ({ notes } = await listNotes(worktree));
    } catch {
      return; // notes are a help, not the file: the editor works without them
    }
    const wanted = new Set(widgets.keys()); // keep expanded widgets expanded
    for (const { handle } of widgets.values()) handle.clear();
    widgets = new Map();
    clearMarks();
    for (const note of notes) {
      if (note.path !== path || !note.from_line) continue;
      const from = Math.min(note.from_line, editor.lineCount()) - 1;
      const to = Math.min(note.to_line || note.from_line, editor.lineCount()) - 1;
      for (let line = from; line <= to; line++) {
        const entry = byLine.get(line) || { notes: [], tint: null };
        entry.notes.push(note);
        byLine.set(line, entry);
      }
    }
    for (const [line, entry] of byLine) {
      const ball = element('span', {
        class: 'note-ball',
        title: entry.notes.map((n) => n.preview).join('\n---\n'),
        'aria-label': `${entry.notes.length} note${entry.notes.length > 1 ? 's' : ''} on line ${line + 1}, click to show`,
      });
      if (entry.notes.length > 1) ball.dataset.count = entry.notes.length;
      editor.setGutterMarker(line, NOTES_GUTTER, ball);
      entry.tint = editor.addLineClass(line, 'background', 'note-line');
      for (const note of entry.notes) {
        if (wanted.has(note.id)) widgets.set(note.id, await addWidget(note));
      }
    }
    sizeWidgets();
  }

  // The note as a block under its last line: where it points, its text, the model's reply if any, Edit and Done.
  // The list carries summaries; the open widget fetches the note in full (getNote) — full text is rendered only here.
  async function addWidget(summary) {
    let note = summary;
    try {
      note = await getNote(summary.id);
    } catch {
      // the widget falls back to the summary's preview when the full note cannot be fetched
    }
    const edit = element('button', { class: 'small', type: 'button', text: 'Edit' });
    edit.addEventListener('click', () => noteEditor?.(summary));
    const node = element('div', { class: 'note-widget' },
      element('div', { class: 'note-widget-head' }, element('span', { class: 'modal-where', text: notePlace(summary) }), edit, doneButton(summary, refresh)),
      element('pre', { class: 'note-quote', text: note.text ?? note.preview }),
      replyBlock(note));
    const line = Math.min(summary.to_line || summary.from_line, editor.lineCount()) - 1;
    const handle = editor.addLineWidget(line, node, { coverGutter: true });
    node.style.width = Math.max(editor.getWrapperElement().clientWidth - 2, 80) + 'px';
    return { handle, node };
  }

  editor.on('gutterClick', (cm, line, gutter, event) => {
    const entry = gutter === NOTES_GUTTER ? byLine.get(line) : null;
    if (!entry) return;
    event.preventDefault();
    for (const note of entry.notes) {
      const open = widgets.get(note.id);
      if (open) {
        open.handle.clear();
        widgets.delete(note.id);
      } else {
        addWidget(note).then((widget) => widgets.set(note.id, widget));
      }
    }
  });

  return { refresh };
}
