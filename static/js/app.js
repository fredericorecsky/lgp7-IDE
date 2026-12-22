// Wiring: the worktree picker, the tree, the title menus and the tabs, and what each click opens; sharing the view
// with other clients (the MCP client) and carrying out the tab commands they send.

import { createActions } from './actions.js';
import { addonRows, toggleWrap } from './addons.js';
import * as api from './api.js';
import { appearanceRows, filesNoticeOn, loadAppearance, setFilesNotice } from './appearance.js';
import { behavioursRows } from './behaviours.js';
import { createCommitBox } from './commit.js';
import { ask, openModal } from './components/modal.js';
import { element } from './dom.js';
import { attachMenu, closeMenu, closePage, openMenuAt, setPagePanel } from './components/menu.js';
import { toast } from './components/toast.js';
import { createNotes, registerNoteEditor, registerNoteOpener } from './note.js';
import { createViewPublisher, listenForCommands } from './share.js';
import { askNewRoot, ensureSetup } from './setup.js';
import { bindShortcuts } from './shortcuts.js';
import { createTabs } from './tabs.js';
import { createTree } from './tree.js';
import { renderWorktreeInfo } from './worktreeinfo.js';
import * as store from './store.js';
import { blameView, dataFileView, diffAndEditorView, diffView, editorView, helpView, infoView, newFileView, notesView, noticeView, pageView, pluginsView, renderedView, svgView, withInfo } from './views.js';
import { shortcutsView } from './shortcutspage.js';
import { termView } from './term.js';

const picker = document.getElementById('worktree');
const filesView = document.getElementById('files-view');
const filesTitleLabel = document.getElementById('files-title-label');
let worktree = null;
let expanded = [];
let changeCount = 0;
let lastChanges = [];
let newFiles = 0;
// True while the tabs of the worktree we leave are closed: they stay remembered and come back with it.
let switching = false;
// True while open tabs are reloaded, so a focus during a reload question does not start another.
let reloading = false;

// After a commit nothing is changed any more: back to all files.
const commitBox = createCommitBox({ worktree: () => worktree, onCommitted: () => setTreeView('all').then(refresh) });

const tabs = createTabs(document.getElementById('tabs'), document.getElementById('views'), document.getElementById('empty'), {
  onChange: remember,
  // Closing a tab often follows a save or a stage: show the tree as git sees it now.
  onClosedByUser: () => refresh(),
});
const tree = createTree(document.getElementById('tree'), {
  onOpenFile: (path) => openTab('file', path),
  onOpenDiff: (path) => openTab('diff', path),
  onFoldersChanged: (folders) => {
    expanded = folders;
    remember();
  },
});

// The files view in the Files title (the title itself says the mode), and on the action screen as a quiet
// indicator (the current view bright).
function showFilesView() {
  const count = changeCount ? ` (${changeCount})` : '';
  filesTitleLabel.textContent = tree.view() === 'changed' ? 'Changed files' : 'All files';
  filesView.textContent = count;
  for (const span of document.querySelectorAll('#mode-pivot [data-view]')) {
    span.classList.toggle('current', span.dataset.view === tree.view());
    if (span.dataset.view === tree.view()) span.setAttribute('aria-current', 'true');
    else span.removeAttribute('aria-current');
  }
}

// The mode pivot on the action screen switches the view on click, as the Files menu or the shortcut does.
for (const span of document.querySelectorAll('#mode-pivot [data-view]')) {
  span.setAttribute('role', 'button');
  span.tabIndex = 0;
  span.addEventListener('click', () => { if (span.dataset.view !== tree.view()) switchTreeView(span.dataset.view); });
  span.addEventListener('keydown', (event) => {
    if ((event.key === 'Enter' || event.key === ' ') && span.dataset.view !== tree.view()) {
      event.preventDefault();
      switchTreeView(span.dataset.view);
    }
  });
}

// A switch the user asked for (menu or Alt+M): a notification says it, unless turned off.
async function switchTreeView(view) {
  await setTreeView(view);
  if (filesNoticeOn()) toast('files', view === 'changed' ? 'changed only' : 'all files');
}

async function setTreeView(view) {
  store.rememberTreeView(view);
  await tree.setView(view);
  showFilesView();
  await refreshStatus();
}

const publisher = createViewPublisher({ worktree: () => worktree, tabs });
const notes = createNotes({ worktree: () => worktree, activeTab: () => tabs.get(tabs.activeId()) });
registerNoteEditor((note) => notes.edit(note));
registerNoteOpener((path, on) => openTab(on === 'diff' ? 'diff' : 'file', path));

// The worktree's terminal: one per worktree — spawn attaches to the running one, else starts a shell.
async function showTerminal() {
  try {
    const { id } = await api.spawnTerm(worktree);
    openTab('term', String(id));
  } catch (error) {
    toast('terminal', `could not start a shell: ${error.message}`);
  }
}

const actions = createActions({
  worktree: () => worktree,
  lastFolder: () => expanded[expanded.length - 1] ?? '',
  openNewFile: () => {
    newFiles += 1;
    openTab('new', String(newFiles));
  },
  openTerminal: showTerminal,
  refresh: () => refresh(),
  note: () => notes.add(),
});

function remember() {
  if (!worktree || switching) return;
  publisher.schedule();
  // New files are not on disk yet: nothing to reopen.
  const open = tabs.openIds().filter((id) => !id.startsWith('new:'));
  const active = open.includes(tabs.activeId()) ? tabs.activeId() : null;
  store.rememberWorktreeState(worktree, { expanded, tabs: open, active });
}

async function buildView(kind, path, tab) {
  if (kind === 'new') return newFileView(worktree, expanded[expanded.length - 1] ?? '', (dirty) => tab.markDirty(dirty));
  if (kind === 'help') return helpView();
  if (kind === 'plugins') return pluginsView(loadPlugins, togglePlugin);
  if (kind === 'appearance') return pageView('Appearance', await appearanceRows());
  if (kind === 'behaviours') return pageView('Behaviours', await behavioursRows());
  if (kind === 'codeeditor') return pageView('Code editor', addonRows());
  if (kind === 'shortcuts') return shortcutsView();
  if (kind === 'notes') return notesView(() => api.listNotes(worktree), () => notes.add({ onWorktree: true }), (note) => notes.edit(note));
  if (kind === 'term') return termView(path);
  if (kind === 'diff') {
    return diffAndEditorView(
      path,
      async () => diffView((await api.fileDiff(worktree, path)).rows, path),
      async () => fileView(path, tab),
      async () => blameView((await api.fileBlame(worktree, path)).lines, path),
      () => loadFileInfo(path),
    );
  }
  // A view that cycles through its own views (svg, a tabled binary) already has an info view in the cycle.
  const inner = await fileView(path, tab);
  return inner.ownInfo ? inner : withInfo(inner, () => loadFileInfo(path));
}

// The file's information with every note on it — with or without lines, left here or over MCP — at the end of
// the left column.
async function loadFileInfo(path) {
  const [info, { notes: fileNotes }] = await Promise.all([api.fileInformation(worktree, path), api.listNotes(worktree)]);
  return infoView(info, fileNotes.filter((note) => note.path === path));
}

async function fileView(path, tab) {
  const file = await api.readFile(worktree, path);
  if (file.kind === 'text') {
    // An svg is text that also renders: preview first, then info, then the source (the editor, kept with changes).
    if (path.toLowerCase().endsWith('.svg')) {
      return svgView(
        path,
        () => renderedView(worktree, path, 'image/svg+xml'),
        async () => infoView(await api.fileInformation(worktree, path)),
        () => editorView(worktree, path, file, (dirty) => tab.markDirty(dirty), () => publisher.schedule(), (name, on) => tab.mark(name, on)),
      );
    }
    return editorView(worktree, path, file, (dirty) => tab.markDirty(dirty), () => publisher.schedule(), (name, on) => tab.mark(name, on));
  }
  if (file.kind === 'raw') return renderedView(worktree, path, file.type);
  // A binary file a plugin tables (parquet): info, then the first rows as a table.
  if (file.table) return dataFileView(worktree, path);
  return noticeView(`${path} is not shown here: ${file.reason}.`);
}

// Closing a diff: if the file still has unstaged changes, offer to stage it. False keeps the tab open.
// The changed file after `path` (in path order, wrapping) that still has something unstaged, or null.
function nextToReview(changes, path) {
  const pending = changes
    .filter(({ code }) => code === '??' || code[1] !== ' ')
    .map((change) => change.path)
    .filter((other) => other !== path)
    .sort();
  return pending.find((other) => other > path) ?? pending[0] ?? null;
}

// Change mode's Alt+A: stage the active tab's file, close it, and open the next file left to review (a diff, or
// the file when it is new), so changes can be gone through one by one. Unsaved edits are saved first, so what is
// staged is what is on screen; a refused save (a plugin found an error) stops here with the tab open.
async function stageAndClose() {
  const id = tabs.activeId();
  const tab = tabs.get(id);
  if (tree.view() !== 'changed' || !tab?.path) return;
  if (tab.isDirty() && !(await tab.save())) return;
  try {
    await api.stageFile(worktree, tab.path);
  } catch (error) {
    await ask(`Could not stage ${tab.path}: ${error.message}`, [{ label: 'OK', value: 'ok' }]);
    return;
  }
  await tabs.close(id, { askFirst: false });
  await refresh();
  const next = nextToReview(lastChanges, tab.path);
  if (!next) return;
  const change = lastChanges.find((entry) => entry.path === next);
  await openTab(change.code === '??' || change.code[0] === 'A' ? 'file' : 'diff', next);
}

// A commit message, asked in a modal (Cmd/Ctrl+Enter commits); null when cancelled or empty.
async function askCommitMessage(path) {
  const message = element('textarea', { class: 'field', rows: '5', placeholder: 'Commit message (Cmd/Ctrl+Enter)', 'aria-label': 'Commit message' });
  const answer = await openModal({
    title: 'Commit',
    content: [element('p', { class: 'modal-where', text: `${path} only: anything else staged stays staged` }), message],
    buttons: [
      { label: 'Cancel', value: 'cancel' },
      { label: 'Commit', value: 'commit', primary: true },
    ],
    onOpen: (modal) => {
      message.focus();
      message.addEventListener('keydown', (event) => {
        if (event.key === 'Enter' && (event.metaKey || event.ctrlKey)) modal.close('commit');
      });
    },
  });
  return answer === 'commit' && message.value.trim() ? message.value : null;
}

// Stage the file and commit it alone. False when anything failed (said so) or the message was cancelled.
async function commitOne(path) {
  const message = await askCommitMessage(path);
  if (!message) return false;
  try {
    await api.stageFile(worktree, path);
    const { commit: hash } = await api.commit(worktree, message, [path]);
    await ask(`Committed ${path} as ${hash}.`, [{ label: 'OK', value: 'ok' }]);
  } catch (error) {
    await ask(`Could not commit ${path}: ${error.message}`, [{ label: 'OK', value: 'ok' }]);
    return false;
  }
  return true;
}

// Closing a diff of a changed file: what to do with its changes. False keeps the tab open; 'discard' closes it
// without asking about unsaved edits (they went with a revert or a stash). Stage and Commit save unsaved edits
// first, so what is staged is what is on screen.
async function offerOnClose(path, tab) {
  const { changes } = await api.gitStatus(worktree);
  const change = changes.find((entry) => entry.path === path);
  if (!change) return true;
  const isNew = change.code === '??' || change.code[0] === 'A';
  const choices = [
    { label: 'Cancel', value: 'cancel' },
    { label: 'Close', value: 'close' },
    ...(change.code[1] !== ' ' ? [{ label: 'Stage', value: 'stage' }] : []),
    { label: 'Commit…', value: 'commit' },
    { label: 'Stash', value: 'stash' },
    ...(isNew ? [] : [{ label: 'Revert…', value: 'revert' }]),
  ];
  const answer = await ask(`${path} has changes.`, choices);
  if (answer === 'cancel') return false;
  if (answer === 'close') return true;
  if ((answer === 'stage' || answer === 'commit') && tab.isDirty() && !(await tab.save())) return false;
  if (answer === 'commit') return commitOne(path);
  if (answer === 'revert') {
    const sure = await ask(`Revert ${path} to HEAD? Its changes, staged or not, are lost.`, [
      { label: 'Cancel', value: 'cancel' },
      { label: 'Revert', value: 'revert' },
    ]);
    if (sure !== 'revert') return false;
  }
  const run = { stage: api.stageFile, stash: api.stashFile, revert: api.revertFile }[answer];
  try {
    await run(worktree, path);
  } catch (error) {
    await ask(`Could not ${answer} ${path}: ${error.message}`, [{ label: 'OK', value: 'ok' }]);
    return false;
  }
  return answer === 'stage' ? true : 'discard';
}

// Closing a new file (untracked, or added and not committed) in change mode: stage it, or commit it alone.
async function offerOnCloseNew(path, tab) {
  if (tree.view() !== 'changed') return true;
  const { changes } = await api.gitStatus(worktree);
  const change = changes.find((entry) => entry.path === path);
  if (!change || !(change.code === '??' || change.code[0] === 'A')) return true;
  const staged = change.code[0] === 'A' && change.code[1] === ' ';
  const answer = await ask(`${path} is new${staged ? ' and staged' : ''}.`, [
    { label: 'Cancel', value: 'cancel' },
    { label: 'Close', value: 'close' },
    ...(staged ? [] : [{ label: 'Stage', value: 'stage' }]),
    { label: 'Commit…', value: 'commit', primary: true },
  ]);
  if (answer === 'cancel') return false;
  if (answer === 'close') return true;
  if (tab.isDirty() && !(await tab.save())) return false;
  if (answer === 'commit') return commitOne(path);
  try {
    await api.stageFile(worktree, path);
  } catch (error) {
    await ask(`Could not stage ${path}: ${error.message}`, [{ label: 'OK', value: 'ok' }]);
    return false;
  }
  return true;
}

const PAGE_TITLES = { help: 'Help', plugins: 'Plugins', appearance: 'Appearance', behaviours: 'Behaviours', codeeditor: 'Code editor', shortcuts: 'Shortcuts', notes: 'Notes' };

// A menu page (Plugins, Appearance, Code editor, Help) is not a tab: it opens as a page over the action screen,
// on top of the menu that opened it; its back button, a click outside or Escape returns to that menu.
async function showPage(kind) {
  const view = await buildView(kind, '', {});
  const back = element('button', { type: 'button', class: 'app-page-back', 'aria-label': 'Back', title: 'Back to the menu', text: '←' });
  const panel = element('div', { class: 'app-page', role: 'dialog', 'aria-label': PAGE_TITLES[kind] },
    element('header', { class: 'app-page-header' }, back),
    element('div', { class: 'app-page-content' }, view.element));
  // stopPropagation: this click must close only the page, not also the menu underneath (the document handler).
  back.addEventListener('click', (event) => { event.stopPropagation(); closePage(); });
  document.querySelector('.main').append(panel);
  setPagePanel(panel);
  view.onShow?.();
  back.focus();
}

async function openTab(kind, path) {
  closePage();
  closeMenu();
  const id = `${kind}:${path}`;
  if (tabs.has(id)) {
    tabs.activate(id);
    return;
  }
  const title = kind === 'new' ? `untitled-${path}` : kind === 'term' ? 'terminal' : path.split('/').pop();
  const tab = { id, title, kindLabel: kind === 'file' ? '' : kind };
  if (kind === 'diff') tab.beforeClose = () => offerOnClose(path, tab);
  if (kind === 'file') tab.beforeClose = () => offerOnCloseNew(path, tab);
  try {
    Object.assign(tab, await buildView(kind, path, tab));
  } catch (error) {
    Object.assign(tab, noticeView(`Could not open ${path}: ${error.message}`));
  }
  tabs.add(tab);
}

async function refreshStatus() {
  const status = await api.gitStatus(worktree);
  changeCount = status.changes.length;
  showFilesView();
  lastChanges = status.changes;
  commitBox.show(status.changes, tree.view());
  actions.renderScreen(document.getElementById('actions'), status.changes, tree.view());
  showWorktreeInfo();
  return status.changes;
}

// A [worktree_shortcuts] combination from the settings: switch the picker to that worktree when it is under the
// root; otherwise the notification says there is no such worktree.
async function switchToWorktree(name) {
  if ([...picker.options].some((option) => option.value === name)) {
    if (picker.value !== name) {
      picker.value = name;  // as the picker's own change does: showWorktree reads the app state, not the DOM
      await showWorktree(name);
    }
  } else {
    toast('shortcut', `no worktree "${name}" under the root`);
  }
}

async function showWorktree(name) {
  switching = true;
  let closed;
  try {
    closed = await tabs.closeAll();
  } finally {
    switching = false;
  }
  if (!closed) {
    // Kept on this worktree, with the tabs closed before the one kept open gone.
    picker.value = worktree;
    remember();
    return;
  }
  worktree = name;
  store.rememberWorktree(name);
  commitBox.reset();
  const state = store.worktreeState(name);
  expanded = state.expanded;
  await tree.show(name, expanded, await refreshStatus());
  for (const id of state.tabs) {
    const [kind, ...rest] = id.split(':');
    await openTab(kind, rest.join(':'));
  }
  if (state.active && tabs.has(state.active)) tabs.activate(state.active);
  remember();
}

async function refresh() {
  await tree.show(worktree, expanded, await refreshStatus());
}

// Files change behind the editor's back (another tool, git, an LLM): the tree's marks and the open tabs follow.
async function catchUp() {
  if (!worktree || reloading) return;
  reloading = true;
  try {
    await refresh();
    for (const tab of tabs.all()) if (tab.reload) await tab.reload();
  } finally {
    reloading = false;
  }
}

function fillPicker(worktrees, selected) {
  picker.replaceChildren(...worktrees.map((name) => new Option(name, name)));
  picker.value = worktrees.includes(selected) ? selected : worktrees[0];
}

async function rescan() {
  const before = [...picker.options].map((option) => option.value);
  const { worktrees } = await api.listWorktrees(true);
  fillPicker(worktrees, worktree);
  if (picker.value !== worktree) await showWorktree(picker.value);
  const added = worktrees.filter((name) => !before.includes(name));
  const gone = before.filter((name) => !worktrees.includes(name));
  toast('rescan', `${worktrees.length} worktrees found`
    + (added.length ? `, new: ${added.join(', ')}` : '')
    + (gone.length ? `, gone: ${gone.join(', ')}` : ''));
}

// The information panel beside the actions; what it shows depends on the mode (the tree's view).
async function showWorktreeInfo() {
  const panel = document.getElementById('worktree-info');
  if (!worktree) {
    panel.hidden = true;
    return;
  }
  try {
    const [info, { notes: left }] = await Promise.all([api.worktreeInfo(worktree), api.listNotes(worktree)]);
    renderWorktreeInfo(panel, { info, notes: left, changes: lastChanges, mode: tree.view() }, {
      add: () => notes.add({ onWorktree: true }),
      edit: (note) => notes.edit(note),
      changed: () => showWorktreeInfo(),
    });
  } catch {
    panel.hidden = true;
  }
}

// Plugins: a dot on the Worktree title when one is not ok; Worktree → Plugins lists them.
const worktreeTitle = document.getElementById('worktree-title');
let plugins = [];

let pluginLog = [];

async function refreshPlugins() {
  try {
    ({ plugins, log: pluginLog } = await api.listPlugins());
  } catch {
    return;
  }
  const broken = plugins.filter((plugin) => plugin.enabled !== false && plugin.status !== 'ok');
  worktreeTitle.classList.toggle('alert', broken.length > 0);
  worktreeTitle.title = broken.length ? `${broken.length} plugin(s) not working: Worktree → Plugins` : '';
}

// The shortcuts as loaded ({action: 'Alt+M'}), for saying them where they apply.
let keys = {};

// Worktree → Change the root: on a change, the page starts over on the new root's worktrees.
async function changeTheRoot() {
  if (tabs.anyDirty()) {
    await ask('Some tabs have unsaved changes. Save or close them first: changing the root starts the page over.', [{ label: 'OK', value: 'ok', primary: true }]);
    return;
  }
  if (await askNewRoot()) window.location.reload();
}

// Worktree → Plugins opens their page as a tab (like Help): asked again each time it shows.
async function loadPlugins() {
  await refreshPlugins();
  return { plugins, log: pluginLog };
}

async function togglePlugin(name, enabled) {
  await api.setPlugin(name, enabled);
  toast('plugins', `${name} ${enabled ? 'on' : 'off'}`);
  return loadPlugins();
}

async function start() {
  // The look first, so the first run's question already wears it (defaults until settings.user.toml exists).
  await loadAppearance();
  await ensureSetup();
  const { worktrees } = await api.listWorktrees();
  fillPicker(worktrees, store.lastWorktree());
  picker.addEventListener('change', () => showWorktree(picker.value));
  // A right-click on selected text (editor or diff) opens the selection's menu; elsewhere the browser's own.
  document.getElementById('views').addEventListener('contextmenu', async (event) => {
    const tab = tabs.get(tabs.activeId());
    if (!tab?.selection?.()) return;
    event.preventDefault();
    openMenuAt(event.clientX, event.clientY, await actions.selectionMenu(tab));
  });
  await tree.setView(store.treeView());
  attachMenu(worktreeTitle, () => [
    { label: 'Change the root', run: changeTheRoot,
      description: 'Choose another folder whose git checkouts become the worktrees. Kept in settings.user.toml.' },
    { label: 'Rescan the root for checkouts', run: rescan,
      description: 'Search the root folder again for git checkouts, so a clone or a worktree made since the start appears in the picker.' },
    { label: worktreeTitle.classList.contains('alert') ? 'Plugins (not all working)' : 'Plugins', page: true, run: () => showPage('plugins'),
      description: 'Every plugin, on or off, whether it works, what it does, and their log.' },
    { label: 'Appearance', page: true, run: () => showPage('appearance'),
      description: 'Skin, light or dark, editor themes, fonts and notifications. Each change applies at once.' },
    { label: 'Behaviours', page: true, run: () => showPage('behaviours'),
      description: 'Switches for how the editor acts (the file info on changed-file tabs, …), kept in settings.user.toml; each change applies at once.' },
    { label: 'Code editor', page: true, run: () => showPage('codeeditor'),
      description: 'The vendored CodeMirror addons, each with an on/off switch kept in this browser; a change applies to the open editors at once.' },
    { label: 'Shortcuts', page: true, run: () => showPage('shortcuts'),
      description: 'The [shortcuts] and [worktree_shortcuts] tables of settings.user.toml; each change is saved and the keys follow at once.' },
    { label: 'Notes', page: true, run: () => showPage('notes'),
      description: 'Every LLM note on this worktree, oldest first; click one to edit or delete it, the button leaves a new one.' },
    '-',
    { label: 'Help', page: true, run: () => showPage('help'),
      description: 'How everything works, and the other documents: quickstart, plugins, design, guidelines.' },
  ]);
  attachMenu(document.getElementById('files-title'), () => [
    { label: 'All files', checked: tree.view() === 'all', run: () => switchTreeView('all'),
      description: 'Every file of the worktree; a click opens the file.' },
    { label: 'Changed only', checked: tree.view() === 'changed', run: () => switchTreeView('changed'),
      description: 'What git sees changed; a click opens the diff. Alt+A stages the open file and opens the next one.' },
    '-',
    { label: 'Refresh', run: refresh, description: 'Read the files and git status again.' },
    '-',
    { label: 'Notify on switch', toggle: filesNoticeOn(), run: setFilesNotice,
      description: `Show a notification when the files view switches, by this menu or by ${keys.mode || 'its shortcut'}.` },
  ], () => (keys.mode ? `press ${keys.mode} to switch between all files and changed only` : ''));
  window.addEventListener('focus', catchUp);
  // A Markdown preview asks for a worktree file its link points to. Only our own preview frames are heard.
  window.addEventListener('message', (event) => {
    const frames = [...document.querySelectorAll('iframe.preview-frame')];
    if (!frames.some((frame) => frame.contentWindow === event.source)) return;
    if (event.data?.type === 'open' && typeof event.data.path === 'string') openTab('file', event.data.path);
  });
  window.addEventListener('beforeunload', (event) => {
    if (tabs.anyDirty()) event.preventDefault();
  });
  if (picker.value) await showWorktree(picker.value);
  refreshPlugins();
  keys = await bindShortcuts({
    mode: () => switchTreeView(tree.view() === 'all' ? 'changed' : 'all'),
    close_tab: () => tabs.closeActive(),
    cycle_tab: () => tabs.cycleActive(),
    llm_note: () => (tabs.activeId() ? notes.add() : notes.add({ onWorktree: true })),
    stage_close: stageAndClose,
    term_wrap: () => {
      const tab = tabs.get(tabs.activeId());
      if (!tab?.toggleWrap) return;
      toast('terminal', `word wrap ${tab.toggleWrap() ? 'on' : 'off'}`);
    },
    editor_wrap: () => toast('editor', `word wrap ${toggleWrap() ? 'on' : 'off'}`),
    // Ctrl+`: show the worktree's terminal tab — and close it when it is the one on screen.
    term_show: async () => {
      const active = tabs.get(tabs.activeId());
      if (active && active.id.startsWith('term:')) {
        await tabs.closeActive();
        return;
      }
      await showTerminal();
    },
  }, switchToWorktree);
  listenForCommands(runCommand);
}

// A command from the server: a plugins' status change, a plugin's notification, or for the worktree on screen only, a file's new problems
// or a tab to open or close (from another client).
async function runCommand({ action, kind, path, worktree: target, title, text }) {
  if (action === 'plugins') return refreshPlugins();
  if (action === 'notify') return toast(title, text);
  if (action === 'notes') {
    showWorktreeInfo();
    // Open file tabs re-draw their gutter balls / note widgets.
    for (const tab of tabs.all()) tab.refreshNotes?.();
    return;
  }
  if (target !== worktree) return;
  if (action === 'worktree') return showWorktreeInfo();
  // A file's editor may be its own tab, or a diff tab switched to the file: both hear about it.
  const editors = [tabs.get(`file:${path}`), tabs.get(`diff:${path}`)].filter(Boolean);
  if (action === 'problems') return Promise.all(editors.map((tab) => tab.refreshProblems?.()));
  if (action === 'checked') return Promise.all(editors.map((tab) => tab.checked?.()));
  if (action === 'open') await openTab(kind, path);
  else if (action === 'close' && tabs.has(`${kind}:${path}`) && (await tabs.close(`${kind}:${path}`))) await refresh();
}

start();
