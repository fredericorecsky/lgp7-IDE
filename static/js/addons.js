// The vendored CodeMirror addons, all loaded in index.html; Worktree → Settings → code editor lists them, each with an
// on/off switch. The state is this browser's (localStorage, like the open tabs); switching one applies to the
// open editors at once (the options CodeMirror takes live) and to the ones opened after.

import { element } from '/static/vendor/lgp7/js/index.js';

const STORAGE_KEY = 'code-addons';

// One row per addon group: the vendored files it loads, what it does, and the editor options and keys enabling
// it sets. `options` may be a function (built when editors open). Rows without options just remember the switch.
const ADDONS = [
  {
    id: 'fold', files: 'foldcode, foldgutter, brace-fold, comment-fold, indent-fold, markdown-fold, xml-fold',
    label: 'Code folding (gutter markers, Ctrl-Q)', on: true,
    options: { gutters: ['CodeMirror-linenumbers', 'CodeMirror-foldgutter'], foldGutter: true },
    keys: { 'Ctrl-Q': 'toggleFold' },
  },
  { id: 'matchbrackets', files: 'matchbrackets', label: 'Highlight the matching bracket', options: { matchBrackets: true } },
  { id: 'closebrackets', files: 'closebrackets', label: 'Auto-close brackets and quotes', options: { autoCloseBrackets: true } },
  { id: 'closetag', files: 'closetag', label: 'Auto-close XML/HTML tags', options: { autoCloseTags: true } },
  { id: 'continuelist', files: 'continuelist', label: 'Continue lists on Enter', keys: { Enter: 'newlineAndIndentContinueMarkdownList' } },
  {
    id: 'comment', files: 'comment, continuecomment', label: 'Comment toggle (Ctrl-/)',
    options: { continueComments: true }, keys: { 'Ctrl-/': 'toggleComment' },
  },
  {
    id: 'search', files: 'search, searchcursor, jump-to-line, matchesonscrollbar, dialog',
    label: 'Search and replace (Ctrl-F, Ctrl-G, Alt-G)',
    keys: {
      'Ctrl-F': 'findPersistent', 'Ctrl-G': 'findPersistentNext', 'Shift-Ctrl-G': 'findPersistentPrev',
      'Shift-Ctrl-F': 'replace', 'Shift-Ctrl-R': 'replaceAll', 'Alt-G': 'jumpToLine',
    },
  },
  { id: 'active-line', files: 'active-line', label: 'Highlight the active line', options: { styleActiveLine: true } },
  { id: 'match-highlighter', files: 'match-highlighter', label: 'Highlight matches of the selection', options: { highlightSelectionMatches: true } },
  {
    id: 'hint', files: 'show-hint, anyword-hint', label: 'Word completion (Ctrl-Space)',
    options: () => ({ hintOptions: { hint: window.CodeMirror.hint.anyword } }), keys: { 'Ctrl-Space': 'autocomplete' },
  },
  { id: 'placeholder', files: 'placeholder', label: 'Placeholder text in empty editors' },
  { id: 'fullscreen', files: 'fullscreen', label: 'Fullscreen (wire a key in views.js to use)' },
];

function load() {
  let saved = {};
  try { saved = JSON.parse(localStorage.getItem(STORAGE_KEY) || '{}'); } catch { /* the defaults below stand in */ }
  const state = {};
  for (const addon of ADDONS) state[addon.id] = addon.id in saved ? !!saved[addon.id] : !!addon.on;
  return state;
}

let state = load();

function save() {
  try { localStorage.setItem(STORAGE_KEY, JSON.stringify(state)); } catch { /* this session only */ }
}

// Word wrap (CodeMirror's lineWrapping) of the text editors: not an addon, but kept in this browser like the
// addon switches and applied the same way; the editor_wrap shortcut toggles it.
const WRAP_KEY = 'code-wrap';

export function wrapOn() {
  try {
    return localStorage.getItem(WRAP_KEY) === 'on';
  } catch {
    return false;
  }
}

// Flip word wrap for the open editors (and the ones opened after); answers the new state.
export function toggleWrap() {
  const on = !wrapOn();
  try {
    localStorage.setItem(WRAP_KEY, on ? 'on' : 'off');
  } catch { /* this session only */ }
  apply();
  return on;
}

// The CodeMirror options of the enabled addons, merged: plain options plus one extraKeys map, and word wrap.
export function addonOptions() {
  const options = {};
  const keys = {};
  for (const addon of ADDONS) {
    if (!state[addon.id]) continue;
    Object.assign(options, typeof addon.options === 'function' ? addon.options() : addon.options);
    Object.assign(keys, addon.keys);
  }
  options.extraKeys = keys;
  options.lineWrapping = wrapOn();
  // The notes gutter is not an addon: noted lines always get their ball, with or without the fold gutter.
  options.gutters = ['CodeMirror-linenumbers', 'CodeMirror-notes',
    ...(options.gutters || []).filter((g) => g !== 'CodeMirror-linenumbers' && g !== 'CodeMirror-notes')];
  return options;
}

const editors = new Set();

// An editor registers here; switching an addon applies to the open ones at once.
export function registerEditor(editor) {
  editors.add(editor);
}

function apply() {
  const options = addonOptions();
  for (const editor of editors) {
    if (!editor.getWrapperElement().isConnected) {
      editors.delete(editor);
      continue;
    }
    for (const [key, value] of Object.entries(options)) editor.setOption(key, value);
  }
}

// Worktree → Settings → code editor, a section of the page: one row per addon, label left, switch right.
export function addonRows() {
  return ADDONS.map((addon) => {
    const box = element('input', { type: 'checkbox', 'aria-label': addon.label });
    box.checked = state[addon.id];
    box.addEventListener('change', () => {
      state[addon.id] = box.checked;
      save();
      apply();
    });
    return element('label', { class: 'appearance-row addon-row', title: `${addon.label} — ${addon.files}` },
      element('span', { text: addon.label }), box);
  });
}
