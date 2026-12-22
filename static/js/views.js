// The contents of a tab: a file in CodeMirror (Markdown beside its preview), a diff, a rendered file, or a notice.
// A file tab reloads what changed on disk, shows the plugins' problems (underline and gutter mark), and shows why
// plugins refused a save; Markdown cycles its layout (split, preview only, file only).

import { ApiError, createFile, fileInformation, fileProblems, fileTable, getDoc, markdownPreviewUrl, rawUrl, readFile, saveFile, sendChanged } from './api.js';
import { ask } from './components/modal.js';
import { clear, element } from './dom.js';
import { addonOptions, registerEditor } from './addons.js';
import { currentTheme, diffInfoOn, register } from './appearance.js';
import { askPath } from './pathpicker.js';
import { isMarkdown, modeFor } from './modes.js';
import { doneButton, noteMarks, notePlace, openNoteEdit, replyBlock } from './note.js';

// Pauses in typing: the frame turns gray after IDLE_MS, the unsaved text goes to the plugins (the file.changed
// event) after CHECK_MS; once they are done the frame is blue again, or red on an error.
const IDLE_MS = 2000;
const CHECK_MS = 3000;

// The Markdown layouts, in the order a click on the active tab goes through them, with the tab's label for each.
const LAYOUTS = [
  { name: 'split', label: '' },
  { name: 'preview', label: 'preview' },
  { name: 'file', label: 'file' },
];

// Save text as a new file: a folder picker from startFolder, asked again while the path exists. False if cancelled.
async function saveAsNew(worktree, startFolder, startName, text) {
  for (;;) {
    const path = await askPath(worktree, startFolder, startName);
    if (!path) return false;
    try {
      await createFile(worktree, path, text);
      return true;
    } catch (error) {
      const reason = error instanceof ApiError && error.status === 409 ? `${path} already exists.` : `Could not save ${path}: ${error.message}`;
      await ask(`${reason} Pick another path.`, [{ label: 'OK', value: 'ok' }]);
      const cut = path.lastIndexOf('/');
      [startFolder, startName] = cut < 0 ? ['', path] : [path.slice(0, cut), path.slice(cut + 1)];
    }
  }
}

// Terminal colours ('ansi' text: a saved plan's output, a log): each colour code hidden, the text after it coloured
// until the next code, as a terminal would. Marks only: the text itself is untouched.
const ANSI_CODE = /\x1b\[([0-9;]*)m/g;
const ANSI_KEPT = new Set(['1', '2', '3', '4', '30', '31', '32', '33', '34', '35', '36', '37', '90', '91', '92', '93', '94', '95', '96', '97']);

function nextAnsiStyle(style, codes) {
  let next = [...style];
  for (const code of (codes || '0').split(';')) {
    if (code === '0' || code === '') next = [];
    else if (code === '39') next = next.filter((kept) => !/^(3|9)\d$/.test(kept));
    else if (ANSI_KEPT.has(code)) next = [...next.filter((kept) => !(/^(3|9)\d$/.test(code) && /^(3|9)\d$/.test(kept))), code];
  }
  return next;
}

function renderAnsi(editor) {
  for (const mark of editor.getAllMarks()) if (mark.ansi) mark.clear();
  let style = [];
  editor.operation(() => {
    editor.eachLine((handle) => {
      const line = editor.getLineNumber(handle);
      const paint = (from, to) => {
        if (to > from && style.length) editor.markText({ line, ch: from }, { line, ch: to }, { className: style.map((code) => `ansi-${code}`).join(' ') }).ansi = true;
      };
      let start = 0;
      for (const match of handle.text.matchAll(ANSI_CODE)) {
        paint(start, match.index);
        editor.markText({ line, ch: match.index }, { line, ch: match.index + match[0].length }, { collapsed: true }).ansi = true;
        style = nextAnsiStyle(style, match[1]);
        start = match.index + match[0].length;
      }
      paint(start, handle.text.length);
    });
  });
}

// onActivity runs on every edit or cursor move, for whoever shares the view (the selection, the unsaved text).
// mark(name, on) sets a state class on the tab: idle (a pause in typing), has-errors (plugins report an error).
export function editorView(worktree, path, file, onDirty, onActivity = () => {}, mark = () => {}) {
  const pane = element('div', { class: 'pane' });
  const view = element('div', { class: 'view' }, pane);
  let preview = null;
  if (isMarkdown(path)) {
    // The preview side (left/right) is a global appearance setting; the CSS turns this view around for "left".
    view.classList.add('with-preview');
    view.dataset.layout = LAYOUTS[0].name;
    preview = element('iframe', { class: 'preview-frame', sandbox: 'allow-scripts', title: `Preview of ${path}`, src: markdownPreviewUrl(worktree, path) });
    view.append(element('div', { class: 'pane' }, preview));
  }
  const editor = window.CodeMirror(pane, {
    value: file.text,
    mode: modeFor(file.language),
    theme: currentTheme(),
    lineNumbers: true,
    lineSeparator: file.newline,
    indentUnit: 4,
    ...addonOptions(),
  });
  register(editor);
  registerEditor(editor);
  let version = file.version;
  let clean = editor.changeGeneration();
  // The disk version the user chose to keep their changes over: not asked about again.
  let keptOver = null;
  let layout = 0;
  let idleTimer = null;
  let checkTimer = null;
  // True from sending the text until the plugins are done with it, unless typing started again.
  let checking = false;
  editor.on('change', (_, change) => {
    onDirty(!editor.isClean(clean));
    mark('idle', false);
    checking = false;
    clearTimeout(idleTimer);
    clearTimeout(checkTimer);
    // setValue (a reload, a formatter) is not typing: nothing to check before the next save or read.
    if (change.origin === 'setValue') return;
    idleTimer = setTimeout(() => mark('idle', true), IDLE_MS);
    checkTimer = setTimeout(() => {
      checking = true;
      sendChanged(worktree, path, editor.getValue()).catch(() => mark('idle', false));
    }, CHECK_MS);
  });

  // The server says the plugins are done with the text sent.
  async function checked() {
    if (!checking) return;
    checking = false;
    await refreshProblems();
    mark('idle', false);
  }
  editor.on('cursorActivity', () => onActivity());

  // The selection as 1-based lines and its text, or null when nothing is selected.
  function selection() {
    if (!editor.somethingSelected()) return null;
    const from = editor.getCursor('from');
    const to = editor.getCursor('to');
    const toLine = to.ch === 0 && to.line > from.line ? to.line : to.line + 1;
    return { path, from_line: from.line + 1, to_line: toLine, text: editor.getSelection() };
  }

  function refreshPreview() {
    if (preview) preview.src = markdownPreviewUrl(worktree, path);
  }

  let marks = [];
  let tintedLines = [];
  // Noted lines get a gutter ball (click opens the note inline); refreshed on disk reloads and 'notes' commands.
  const fileNotes = noteMarks(editor, worktree, path);

  // Problems from plugins: an underline on the range with the message on hover, and the line tinted (red for an
  // error, amber for a warning).
  function showProblems(problems) {
    for (const textMark of marks) textMark.clear();
    marks = [];
    for (const { handle, className } of tintedLines) editor.removeLineClass(handle, 'background', className);
    tintedLines = [];
    mark('has-errors', problems.some((problem) => problem.severity === 'error'));
    const byLine = new Map();
    for (const problem of problems) {
      const line = Math.min(Math.max(problem.line, 1), editor.lineCount()) - 1;
      const title = `${problem.message} (${problem.plugin})`;
      const from = { line, ch: Math.max(problem.column - 1, 0) };
      let to = problem.end_line ? { line: problem.end_line - 1, ch: (problem.end_column ?? Infinity) - 1 } : { line, ch: Infinity };
      if (window.CodeMirror.cmpPos(to, from) <= 0) to = { line, ch: Infinity };
      if (from.ch >= editor.getLine(line).length) from.ch = Math.max(editor.getLine(line).length - 1, 0);
      const className = `problem-mark problem-${problem.severity}`;
      marks.push(editor.markText(from, to, { className, attributes: { title } }));
      byLine.set(line, byLine.get(line) || problem.severity === 'error');
    }
    for (const [line, errors] of byLine) {
      const className = `problem-line-${errors ? 'error' : 'warning'}`;
      tintedLines.push({ handle: editor.addLineClass(line, 'background', className), className });
    }
  }

  async function refreshProblems() {
    try {
      showProblems((await fileProblems(worktree, path)).problems);
    } catch {
      // Problems are a help, not the file: the tab works without them.
    }
  }

  // A plugin action's text, as an edit: unsaved, undoable, cursor and scroll kept.
  function applyText(text) {
    const cursor = editor.getCursor();
    const { left, top } = editor.getScrollInfo();
    editor.replaceRange(text, { line: 0, ch: 0 }, { line: editor.lastLine(), ch: editor.getLine(editor.lastLine()).length }, 'plugin');
    editor.setCursor(cursor);
    editor.scrollTo(left, top);
  }

  // New text in the editor, keeping the cursor and the scroll where they were.
  function replaceText(text) {
    const cursor = editor.getCursor();
    const { left, top } = editor.getScrollInfo();
    editor.setValue(text);
    editor.setCursor(cursor);
    editor.scrollTo(left, top);
  }

  // Take the text on disk.
  function load(disk) {
    replaceText(disk.text);
    if (file.language === 'ansi') renderAnsi(editor);
    version = disk.version;
    keptOver = null;
    clean = editor.changeGeneration();
    onDirty(false);
    refreshPreview();
    refreshProblems();
    fileNotes.refresh();
  }

  // Plugins refused the save: show their problems and put the cursor on the first.
  async function showRefusal(problems) {
    showProblems(problems);
    const lines = problems.map((problem) => `Line ${problem.line}: ${problem.message} (${problem.plugin})`);
    await ask(`${path} was not saved.\n\n${lines.join('\n')}`, [{ label: 'OK', value: 'ok' }]);
    const [first] = problems;
    if (first) editor.setCursor({ line: first.line - 1, ch: Math.max(first.column - 1, 0) });
    editor.focus();
  }

  // The file changed on disk while this tab has unsaved changes. True once the new text is loaded.
  async function resolveConflict(disk, reason) {
    const answer = await ask(`${path} changed on disk${reason}.`, [
      { label: 'Keep mine', value: 'keep' },
      { label: 'Save mine as…', value: 'save-as' },
      { label: 'Load new', value: 'load' },
    ]);
    if (answer === 'save-as') {
      const cut = path.lastIndexOf('/');
      if (!(await saveAsNew(worktree, path.slice(0, Math.max(cut, 0)), path.slice(cut + 1), editor.getValue()))) return false;
    } else if (answer !== 'load') {
      keptOver = disk.version;
      return false;
    }
    load(disk);
    return true;
  }

  // Plugins may refuse the save (422, with problems) or save a formatted text, which then replaces the editor's.
  async function save() {
    let saved;
    try {
      saved = await saveFile(worktree, path, editor.getValue(), version);
    } catch (error) {
      if (error instanceof ApiError && error.status === 422) {
        await showRefusal(error.details.problems ?? []);
        return false;
      }
      if (!(error instanceof ApiError && error.status === 409)) throw error;
      await resolveConflict(await readFile(worktree, path), ', so your changes were not saved');
      return false;
    }
    version = saved.version;
    if (saved.text !== editor.getValue()) replaceText(saved.text);
    showProblems(saved.problems);
    keptOver = null;
    clean = editor.changeGeneration();
    onDirty(false);
    refreshPreview();
    return true;
  }

  // Coming back to the page: a clean tab takes what changed on disk, a tab with changes asks once per disk version.
  // A file gone or no longer text is left as it is.
  async function reload() {
    let disk;
    try {
      disk = await readFile(worktree, path);
    } catch {
      return;
    }
    if (disk.kind !== 'text' || disk.version === version || disk.version === keptOver) return;
    if (editor.isClean(clean)) load(disk);
    else await resolveConflict(disk, ' while you have unsaved changes');
  }

  // Markdown only: the next layout, answering the tab's label for it.
  function cycle() {
    layout = (layout + 1) % LAYOUTS.length;
    view.dataset.layout = LAYOUTS[layout].name;
    editor.refresh();
    return LAYOUTS[layout].label;
  }

  refreshProblems();
  if (file.language === 'ansi') renderAnsi(editor);
  fileNotes.refresh();

  return {
    element: view,
    isDirty: () => !editor.isClean(clean),
    save,
    onShow: () => editor.refresh(),
    reload,
    refreshProblems,
    refreshNotes: () => fileNotes.refresh(),
    checked,
    applyText,
    cycle: preview ? cycle : undefined,
    atLastLayout: () => layout === LAYOUTS.length - 1,
    path,
    selection,
    text: () => editor.getValue(),
  };
}

// A file that does not exist yet. Saving (on close) asks where it goes in a folder picker; a path that exists is
// refused and asked again.
export function newFileView(worktree, folder, onDirty) {
  const pane = element('div', { class: 'pane' });
  const editor = window.CodeMirror(pane, {
    value: '',
    theme: currentTheme(),
    lineNumbers: true,
    indentUnit: 4,
    ...addonOptions(),
  });
  register(editor);
  registerEditor(editor);
  editor.on('change', () => onDirty(editor.getValue() !== ''));

  return {
    element: element('div', { class: 'view' }, pane),
    isDirty: () => editor.getValue() !== '',
    save: () => saveAsNew(worktree, folder, '', editor.getValue()),
    onShow: () => {
      editor.refresh();
      editor.focus();
    },
  };
}

// A diff row as the lines a note quotes: '-' for HEAD, '+' for the working copy, ' ' for both.
function quotedLines(row) {
  if (row.kind === 'same') return [` ${row.right}`];
  return [...(row.left_no != null ? [`-${row.left}`] : []), ...(row.right_no != null ? [`+${row.right}`] : [])];
}

// path: the file the diff is of, so a note can be left on it.
export function diffView(rows, path) {
  // Column widths up front: a fixed table otherwise sizes its columns from the first row, often a fold.
  const columns = element(
    'colgroup',
    {},
    element('col', { class: 'no' }),
    element('col', {}),
    element('col', { class: 'no' }),
    element('col', {}),
  );
  const table = element('table', { class: 'diff' }, columns);
  const rowOf = new Map();
  for (const row of rows) {
    if (row.kind === 'fold') {
      table.append(element('tr', { class: 'fold' }, element('td', { colspan: '4', text: `… ${row.count} unchanged lines …` })));
      continue;
    }
    const line = element(
      'tr',
      { class: row.kind },
      element('td', { class: 'no', text: row.left_no ?? '' }),
      element('td', { class: 'old', text: row.left ?? '' }),
      element('td', { class: 'no', text: row.right_no ?? '' }),
      element('td', { class: 'new', text: row.right ?? '' }),
    );
    rowOf.set(line, row);
    table.append(line);
  }

  // The selected rows as a note's lines: the working copy's numbers where there are any, HEAD's otherwise.
  function selection() {
    const chosen = window.getSelection();
    if (!chosen || chosen.isCollapsed || !table.contains(chosen.anchorNode)) return null;
    const picked = [...rowOf].filter(([line]) => chosen.containsNode(line, true)).map(([, row]) => row);
    if (!picked.length) return null;
    const right = picked.map((row) => row.right_no).filter((no) => no != null);
    const numbers = right.length ? right : picked.map((row) => row.left_no);
    return { path, from_line: Math.min(...numbers), to_line: Math.max(...numbers), text: picked.flatMap(quotedLines).join('\n') };
  }

  const changed = rows.some((row) => row.kind !== 'fold' && row.kind !== 'same');
  const content = changed ? table : element('p', { class: 'notice muted', text: 'No difference with HEAD.' });
  return { ...staticView(element('div', { class: 'pane' }, content)), path, selection, noteOn: () => 'diff' };
}

// A diff tab whose views a click on the active tab cycles: the diff, the file's editor, the file's blame, and —
// only while the appearance setting has it on — the file's information (with its notes), and back. The editor is
// made on the first switch and kept (with its unsaved changes); the diff, the blame and the info are fetched
// again each time they show, so they follow the file as saved. Everything a tab is asked goes to the view on
// screen, except unsaved changes, which belong to the editor.
const ALL_VIEWS = ['diff', 'edit', 'blame', 'info'];

export async function diffAndEditorView(path, loadDiff, loadEditor, loadBlame, loadInfo) {
  // The file info joins the cycle only while the setting says so; read each cycle, so the Appearance page's change
  // applies to the open tabs at once.
  const views = () => (loadInfo && diffInfoOn() ? ALL_VIEWS : ALL_VIEWS.slice(0, 3));
  const shown = { diff: await loadDiff(), edit: null, blame: null, info: null };
  let showing = 'diff';
  const view = element('div', { class: 'view' }, shown.diff.element);
  const current = () => shown[showing];

  // The view to show next: the editor once made is kept, the diff, the blame and the info are fetched fresh.
  async function load(name) {
    if (name === 'edit') return shown.edit ?? loadEditor();
    if (name === 'info') return loadInfo();
    return name === 'diff' ? loadDiff() : loadBlame();
  }

  async function cycle() {
    const list = views();
    const next = list[(list.indexOf(showing) + 1) % list.length];
    try {
      const fresh = await load(next);
      if (shown[next] && shown[next] !== fresh) shown[next].element.replaceWith(fresh.element);
      else if (!shown[next]) view.append(fresh.element);
      shown[next] = fresh;
      showing = next;
    } catch {
      // The file cannot be opened (deleted), or has no history: stay on what is shown.
    }
    // Every view made so far, even one the setting has since dropped from the cycle (a cached info pane).
    for (const name of Object.keys(shown)) if (shown[name]) shown[name].element.hidden = name !== showing;
    current().onShow();
    return showing;
  }

  const editor = () => shown.edit;
  return {
    element: view,
    path,
    cycle,
    noteOn: () => (showing === 'diff' ? 'diff' : showing === 'info' ? 'info' : 'file'),
    isDirty: () => editor()?.isDirty() ?? false,
    save: async () => (editor() ? editor().save() : true),
    onShow: () => current().onShow(),
    selection: () => current().selection?.() ?? null,
    text: () => editor()?.text?.() ?? '',
    reload: async () => editor()?.reload?.(),
    refreshProblems: async () => editor()?.refreshProblems?.(),
    refreshNotes: async () => {
      await editor()?.refreshNotes?.();
      if (shown.info) {
        const fresh = await loadInfo();
        fresh.element.hidden = showing !== 'info';
        shown.info.element.replaceWith(fresh.element);
        shown.info = fresh;
      }
    },
    checked: async () => editor()?.checked?.(),
    // Plugin actions edit the text only while the editor shows.
    applyText: (text) => (showing === 'edit' ? editor()?.applyText?.(text) : undefined),
  };
}

// Blame: each line of the working copy with its last commit (hash, date, author, subject), the commit shown once per
// run of lines; lines not committed yet say so.
export function blameView(lines, path) {
  const table = element('table', { class: 'blame' });
  let previous;
  for (const { line, text, hash, date, author, summary } of lines) {
    const first = hash !== previous;
    previous = hash;
    const commit = hash ? `${hash} ${date} ${author}` : 'not committed';
    table.append(
      element(
        'tr',
        { class: first ? 'first' : '' },
        element('td', { class: 'commit', text: first ? commit : '', title: summary ?? '' }),
        element('td', { class: 'summary', text: first ? summary ?? '' : '', title: summary ?? '' }),
        element('td', { class: 'no', text: String(line) }),
        element('td', { class: 'code', text }),
      ),
    );
  }
  const content = lines.length ? table : element('p', { class: 'notice muted', text: 'Empty file.' });
  return { ...staticView(element('div', { class: 'pane' }, content)), path };
}

// A section of file information: its title (and plugin), key/value rows, and text (folded when long).
function infoSection({ title, rows, text, plugin }) {
  const head = element('h3', {}, title, plugin ? element('span', { class: 'muted', text: ` · ${plugin}` }) : null);
  const parts = [head];
  if (rows?.length) {
    parts.push(element('table', { class: 'info-rows' }, ...rows.map(([key, value]) => element('tr', {}, element('th', { text: key }), element('td', { text: value })))));
  }
  if (text) {
    const pre = element('pre', { class: 'info-text', text });
    parts.push(text.split('\n').length > 12 ? element('details', {}, element('summary', { text: 'Show' }), pre) : pre);
  }
  return element('section', { class: 'info-section' }, ...parts);
}

// A file's information, two columns: left what is true of any file (file system, text, git) plus, at its end, the
// notes left on the file (any: with lines or not, from the editor or over MCP); right what the plugins know of this
// kind of file, after the problems.
export function infoView({ general, plugins, problems }, fileNotes = []) {
  const left = element('div', { class: 'info-column' }, ...general.map(infoSection));
  if (fileNotes.length) {
    const list = element('ul', { class: 'notes-list' }, ...fileNotes.map((note) => {
      const item = element('button', { type: 'button', class: 'note-item', title: 'Edit or delete' },
        element('span', { class: 'note-place', text: notePlace(note) }),
        element('span', { class: 'note-text', text: note.text }),
        replyBlock(note));
      item.addEventListener('click', () => openNoteEdit(note));
      const li = element('li', {}, item, doneButton(note, () => li.remove()));
      return li;
    }));
    left.append(element('section', { class: 'info-section' }, element('h3', {}, 'Notes'), list));
  }
  const right = element('div', { class: 'info-column' });
  if (problems.length) {
    right.append(infoSection({ title: 'Problems', rows: problems.map((p) => [`Line ${p.line} (${p.plugin})`, `${p.severity}: ${p.message}`]) }));
  }
  right.append(...plugins.map(infoSection));
  if (!right.children.length) right.append(element('p', { class: 'muted', text: 'No plugin has anything on this kind of file.' }));
  const pane = element('div', { class: 'pane info' }, left, right);

  // Text selected in the information: quoted by an LLM note, which points at the file (no lines).
  function selection() {
    const chosen = window.getSelection();
    if (!chosen || chosen.isCollapsed || !pane.contains(chosen.anchorNode)) return null;
    const text = chosen.toString().trim();
    return text ? { from_line: null, to_line: null, text } : null;
  }

  return { ...staticView(pane), selection, noteOn: () => 'info' };
}

// While a file's information is gathered: a spinner and a line saying so.
function waitingView() {
  const waiting = element('div', { class: 'info-waiting', role: 'status' }, element('span', { class: 'spinner', 'aria-hidden': 'true' }), 'Gathering the file’s information…');
  return staticView(element('div', { class: 'pane' }, waiting));
}

// A file tab with an Info view at the end of its cycle: file → info → file; Markdown split → preview → file → info.
// The info is fetched each time it shows. While it shows, the tab has no selection (notes go on the file).
export function withInfo(inner, loadInfo) {
  let info = null;
  let showing = 'inner';
  const view = element('div', { class: 'view' }, inner.element);

  // Swap what the info side shows (the waiting view, then the answer), keeping it hidden when not on screen.
  function showInfo(next) {
    if (info) info.element.replaceWith(next.element);
    else view.append(next.element);
    info = next;
    info.element.hidden = showing !== 'info';
  }

  async function cycle() {
    let label = '';
    if (showing === 'inner' && inner.cycle && !inner.atLastLayout()) return inner.cycle();
    if (showing === 'inner') {
      // The information can take a while (Docker, ruff, PyPI): a waiting view at once, the answer when it comes.
      showing = 'info';
      label = 'info';
      const waiting = waitingView();
      showInfo(waiting);
      loadInfo()
        .catch((error) => noticeView(`No information: ${error.message}`))
        .then((fresh) => {
          if (info === waiting) showInfo(fresh);
        });
    } else {
      showing = 'inner';
      if (inner.cycle) label = await inner.cycle();
    }
    inner.element.hidden = showing !== 'inner';
    if (info) info.element.hidden = showing !== 'info';
    (showing === 'inner' ? inner : info).onShow();
    return label;
  }

  return {
    ...inner,
    element: view,
    cycle,
    onShow: () => (showing === 'inner' ? inner : info).onShow(),
    selection: () => (showing === 'inner' ? inner.selection?.() ?? null : info?.selection?.() ?? null),
    noteOn: () => (showing === 'info' ? 'info' : inner.noteOn?.() ?? 'file'),
    // Plugin actions edit the text, so only while the file shows.
    applyText: (text) => (showing === 'inner' ? inner.applyText?.(text) : undefined),
  };
}

// Worktree → Help: the editor's own documents in the page's own type and colours, not a preview. A pivot row on
// top moves between them; links to another of them open it here, #anchors scroll. The HTML is the server's
// rendering of documents shipped with the editor, raw HTML left out.
export function helpView() {
  const pivot = element('nav', { class: 'pivot', 'aria-label': 'Documents' });
  const body = element('article', { class: 'doc' });
  const pane = element('div', { class: 'pane doc-page' }, pivot, body);
  let docs = [];

  async function show(name, anchor = '') {
    let answer;
    try {
      answer = await getDoc(name);
    } catch (error) {
      body.replaceChildren(element('p', { class: 'muted', text: `Could not open it: ${error.message}` }));
      return;
    }
    docs = answer.docs;
    clear(pivot);
    for (const doc of docs) {
      const link = element('button', { type: 'button', class: doc.name === answer.name ? 'current' : '', text: doc.title.toLowerCase() });
      if (doc.name === answer.name) link.setAttribute('aria-current', 'page');
      link.addEventListener('click', () => show(doc.name));
      pivot.append(link);
    }
    body.innerHTML = answer.html;
    const target = anchor && body.querySelector(`[id="${CSS.escape(anchor)}"]`);
    if (target) target.scrollIntoView();
    else pane.scrollTop = 0;
  }

  body.addEventListener('click', (event) => {
    const link = event.target.closest('a');
    if (!link) return;
    event.preventDefault();
    const href = link.getAttribute('href') || '';
    if (href.startsWith('#')) {
      body.querySelector(`[id="${CSS.escape(href.slice(1))}"]`)?.scrollIntoView();
      return;
    }
    const path = link.dataset.path?.split('#')[0];
    const doc = docs.find((entry) => entry.path === path);
    if (doc) show(doc.name, (link.getAttribute('href') || '').split('#')[1] || '');
  });
  show('help');
  return staticView(pane);
}

export function renderedView(worktree, path, type) {
  const url = rawUrl(worktree, path);
  let media;
  if (type.startsWith('image/')) media = element('img', { class: 'raw-media', src: url, alt: path });
  else if (type.startsWith('video/')) media = element('video', { class: 'raw-media', src: url, controls: '' });
  else if (type.startsWith('audio/')) media = element('audio', { src: url, controls: '' });
  else media = element('iframe', { class: 'raw-frame', src: url, title: path });
  const pane = element('div', { class: type === 'application/pdf' ? 'pane' : 'pane raw-pane' }, media);
  return staticView(pane);
}

// A tab with several views, cycled by a click on the active tab: `order` names them, `labels` what the tab's header
// says for each, load(name) makes (or refetches) a view, keep(name) whether a made view is kept as it is (the
// editor keeps its unsaved changes; the others are fetched again each time they show). What the shown view
// answers (dirty, save, selection, plugin actions) is what the tab answers.
export async function cycledViews(path, order, labels, load, keep = () => false) {
  const made = {};
  let showing = order[0];
  const view = element('div', { class: 'view' });

  async function show(name) {
    const fresh = keep(name) && made[name] ? made[name] : await load(name);
    if (made[name] && made[name] !== fresh) made[name].element.replaceWith(fresh.element);
    else if (!made[name]) view.append(fresh.element);
    made[name] = fresh;
    showing = name;
    for (const other of order) if (made[other]) made[other].element.hidden = other !== name;
    fresh.onShow();
  }

  await show(order[0]);

  async function cycle() {
    const next = order[(order.indexOf(showing) + 1) % order.length];
    try {
      await show(next);
    } catch {
      // The view cannot be made (the file is gone): stay on what is shown.
    }
    return labels[showing];
  }

  const current = () => made[showing];
  return {
    element: view,
    path,
    cycle,
    ownInfo: true,  // the cycle already includes an info view: do not wrap this tab in another one
    onShow: () => current().onShow(),
    isDirty: () => current().isDirty?.() ?? false,
    save: async () => current().save?.() ?? true,
    selection: () => current().selection?.() ?? null,
    noteOn: () => current().noteOn?.() ?? 'file',
    applyText: (text) => current().applyText?.(text),
    text: () => current().text?.() ?? '',
    reload: async () => current().reload?.(),
    refreshProblems: async () => current().refreshProblems?.(),
    checked: async () => current().checked?.(),
  };
}

// An svg tab: preview (the rendered image) → info → source (the editor, kept with its unsaved changes) → preview.
export function svgView(path, loadPreview, loadInfo, loadSource) {
  const loaders = { preview: loadPreview, info: loadInfo, source: loadSource };
  return cycledViews(path, ['preview', 'info', 'source'], { preview: '', info: 'info', source: 'file' },
    (name) => loaders[name](), (name) => name === 'source');
}

// The data view of a tabled file (parquet): the columns as headers (their types on hover), a row number first,
// null cells muted, and a caption saying how many rows of the total these are.
export function dataTableView({ columns, rows, total, note }) {
  const table = element('table', { class: 'data-table' },
    element('colgroup', {}, element('col', { class: 'no' }), ...columns.map(() => element('col', {}))),
    element('thead', {}, element('tr', {}, element('th', { class: 'no', text: '#' }),
      ...columns.map((column) => element('th', { text: column.name, title: column.type })))),
    element('tbody', {}, ...rows.map((row, index) => element('tr', {},
      element('td', { class: 'no', text: String(index + 1) }),
      ...row.map((value) => element('td', { class: value === null ? 'null' : '', text: value === null ? 'null' : String(value) }))))));
  const caption = element('p', { class: 'muted data-caption', text: `First ${rows.length} of ${total.toLocaleString()} rows${note ? ` — ${note}` : ''}` });
  return staticView(element('div', { class: 'pane data-pane' }, caption, table));
}

// A binary file a plugin tables (parquet): info → data → info. The data view is the plugin's first rows; when they
// cannot be read, a notice says why.
export function dataFileView(worktree, path) {
  return cycledViews(path, ['info', 'data'], { info: 'info', data: 'data' }, async (name) => {
    if (name === 'info') return infoView(await fileInformation(worktree, path));
    try {
      return dataTableView(await fileTable(worktree, path, 200));
    } catch (error) {
      return noticeView(`Could not read the rows: ${error.message}`);
    }
  });
}

// Worktree → Plugins, as a page like the others: the title, then a pivot (plugins, log) as in Help. The plugins
// tab is a menu page's shape (as Worktree's own menu): the plugins as a list on the left — each a small toggle, its
// name, and [ok]/[fail] in words when on — and on the right what the hovered or focused plugin does (its
// docstring); a click pins one, and its own log lines appear under its description. The log tab shows the whole
// log. load() answers {plugins, log} and runs again each time the page shows; toggle(name, on) answers the same
// after the change.
export function pluginsView(load, toggle) {
  const list = element('div', { class: 'menu-page-items plugins-list', role: 'menu', 'aria-label': 'Plugins' });
  const about = element('div', { class: 'menu-page-about plugins-about', 'aria-live': 'polite' });
  const pluginsTab = element('div', { class: 'plugins-tab' }, element('div', { class: 'menu-page-body' }, list, about));
  const logPre = element('pre', { class: 'plugins-log', 'aria-label': 'Plugins log' });
  const logTab = element('div', { class: 'plugins-log-tab' }, logPre);
  const pivot = element('nav', { class: 'pivot', 'aria-label': 'Plugins page' });
  const pluginsButton = element('button', { type: 'button', class: 'current', text: 'plugins', 'aria-current': 'page' });
  const logButton = element('button', { type: 'button', text: 'log', 'aria-current': 'false' });
  pivot.append(pluginsButton, logButton);
  logTab.hidden = true;
  const page = element('div', { class: 'pane page plugins-page' }, element('h2', { class: 'label', text: 'Plugins' }), pivot, pluginsTab, logTab);
  let answer = { plugins: [], log: [] };
  let picked = null;

  function showTab(which) {
    for (const [name, button, pane] of [['plugins', pluginsButton, pluginsTab], ['log', logButton, logTab]]) {
      const on = name === which;
      button.classList.toggle('current', on);
      button.setAttribute('aria-current', on ? 'page' : 'false');
      pane.hidden = !on;
    }
  }
  pluginsButton.addEventListener('click', () => showTab('plugins'));
  logButton.addEventListener('click', () => showTab('log'));

  function logText(lines) {
    return lines.map(({ at, plugin, message }) => `${at}  ${plugin}  ${message}`).join('\n') || 'Nothing logged yet.';
  }

  // The side pane: the plugin's description (its docstring), and when it is the picked one, its own log lines.
  function describe(plugin) {
    clear(about);
    const [summary, ...rest] = (plugin.description || 'No description.').split(/\n\s*\n/);
    about.append(
      element('p', { class: 'plugins-summary', text: summary.replace(/\s*\n\s*/g, ' ') }),
      ...rest.map((paragraph) => element('p', { class: 'plugins-more', text: paragraph.replace(/\s*\n\s*/g, ' ') })),
    );
    if (picked === plugin.name) {
      about.append(
        element('h3', { class: 'label plugins-sub', text: 'Log' }),
        element('pre', { class: 'plugins-log', text: logText(answer.log.filter((line) => line.plugin === plugin.name)) }),
      );
    }
  }

  function renderLog() {
    logPre.textContent = logText(answer.log);
    logPre.scrollTop = logPre.scrollHeight;
  }

  // A toggle in words and shape: the state is said ("on" / "off"), the switch only repeats it.
  function switchFor(plugin) {
    const button = element('button', { type: 'button', class: 'switch', role: 'switch', 'aria-checked': String(plugin.enabled), 'aria-label': `${plugin.name} enabled` },
      element('span', { class: 'switch-track', 'aria-hidden': 'true' }, element('span', { class: 'switch-thumb' })),
      element('span', { class: 'switch-text', text: plugin.enabled ? 'on' : 'off' }));
    button.addEventListener('click', async (event) => {
      event.stopPropagation();
      button.disabled = true;
      try {
        answer = await toggle(plugin.name, !plugin.enabled);
      } catch (error) {
        button.disabled = false;
        return;
      }
      render();
    });
    return button;
  }

  function render() {
    clear(list);
    for (const plugin of answer.plugins) {
      // Every plugin keeps its row and switch, working or not — a failing one is muted and says [fail]; why it
      // fails is in the side pane and the log tab, not inline.
      const failing = plugin.enabled && plugin.status !== 'ok';
      const state = !plugin.enabled ? '' : failing ? '[fail]' : '[ok]';
      const name = element('button', { type: 'button', class: 'menu-item plugins-name', text: plugin.name, 'aria-pressed': String(plugin.name === picked) });
      name.addEventListener('mouseenter', () => describe(plugin));
      name.addEventListener('focus', () => describe(plugin));
      name.addEventListener('click', () => {
        picked = plugin.name === picked ? null : plugin.name;
        for (const other of list.querySelectorAll('.plugins-name')) other.setAttribute('aria-pressed', String(picked !== null && other.textContent === picked));
        describe(plugin);
      });
      list.append(element('div', { class: `plugins-entry ${!plugin.enabled ? 'plugins-off' : ''} ${failing ? 'plugins-failing' : ''}` },
        switchFor(plugin),
        name,
        element('span', { class: 'plugins-state', text: state })));
    }
    if (!answer.plugins.length) list.append(element('p', { class: 'muted', text: 'No plugins found.' }));
    renderLog();
    const shown = answer.plugins.find(({ name }) => name === picked) ?? answer.plugins[0];
    if (shown) describe(shown);
  }

  async function show() {
    try {
      answer = await load();
    } catch (error) {
      clear(list);
      list.append(element('p', { class: 'muted', text: `Could not ask the plugins: ${error.message}` }));
      clear(about);
      logPre.textContent = '';
      return;
    }
    render();
  }
  show();
  return { ...staticView(page), onShow: show };
}

// A page of controls in a tab (Appearance): a title and its rows, nothing to save.
export function pageView(title, rows) {
  return staticView(element('div', { class: 'pane page' }, element('h2', { class: 'label', text: title }), ...rows));
}

// Worktree → Notes: every LLM note on the worktree, oldest first; a click on one edits or deletes it, the button
// leaves a new one on the worktree. Reloaded each time the page shows.
export function notesView(load, add, edit) {
  const list = element('ul', { class: 'notes-list' });
  const addButton = element('button', { type: 'button', class: 'small add-note', text: 'Add a note' });
  const page = element('div', { class: 'pane page' }, element('h2', { class: 'label', text: 'Notes' }), addButton, list);
  async function show() {
    let notes = [];
    try {
      ({ notes } = await load());
    } catch {
      notes = [];
    }
    clear(list);
    if (!notes.length) list.append(element('li', { class: 'muted', text: 'No notes yet.' }));
    for (const note of notes) {
      const item = element('button', { type: 'button', class: 'note-item', title: 'Edit or delete' },
        element('span', { class: 'note-place', text: notePlace(note) }),
        element('span', { class: 'note-text', text: note.text }),
        replyBlock(note));
      item.addEventListener('click', async () => { if (await edit(note)) await show(); });
      list.append(element('li', {}, item, doneButton(note, show)));
    }
  }
  addButton.addEventListener('click', async () => { if (await add()) await show(); });
  show();
  return { ...staticView(page), onShow: show };
}

export function noticeView(text) {
  return staticView(element('div', { class: 'pane' }, element('p', { class: 'notice muted', text })));
}

function staticView(pane) {
  return { element: element('div', { class: 'view' }, pane), isDirty: () => false, save: async () => true, onShow: () => {} };
}
