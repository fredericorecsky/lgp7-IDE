// Wiring: the worktree picker, the tree, the title menus and the tabs, and what each click opens; sharing the view
// with other clients (the MCP client) and carrying out the tab commands they send.

import { createActions } from './actions.js';
import { toggleWrap } from './addons.js';
import * as api from './api.js';
import { filesNoticeOn, loadAppearance, setFilesNotice } from './appearance.js';
import { attachCodeblockCopy, copyText } from '/static/vendor/lgp7/js/index.js';
import { createCommitBox } from './commit.js';
import { ask, openModal } from '/static/vendor/lgp7/js/index.js';
import { element } from '/static/vendor/lgp7/js/index.js';
import { attachMenu, closeMenu, closePage, openSheet, openMenuAt } from '/static/vendor/lgp7/js/index.js';
import { toast } from '/static/vendor/lgp7/js/index.js';
import { createNotes, registerNoteEditor, registerNoteOpener } from './note.js';
import { createViewPublisher, listenForCommands, startEvents } from './share.js';
import { askNewRoot, ensureSetup } from './setup.js';
import { aiView } from './aiview.js';
import { bindShortcuts, reloadShortcuts } from './shortcuts.js';
import { createTabs } from '/static/vendor/lgp7/js/index.js';
import { createTree } from '/static/vendor/lgp7/js/index.js';
import { renderWorktreeInfo } from './worktreeinfo.js';
import * as store from './store.js';
import { isMarkdown } from './modes.js';
import { isRunbookMarkdown } from './runbook.js';
import { blameView, dataFileView, diffAndEditorView, diffView, editorView, helpView, infoView, newFileView, notesView, noticeView, pluginsView, renderedView, runbookFileView, settingsView, svgView, withInfo } from './views.js';
import { termView } from './term.js';

const picker = document.getElementById('worktree');
const filesView = document.getElementById('files-view');
const filesTitleLabel = document.getElementById('files-title-label');
let worktree = null;
// The default_worktree setting (as a picker name, from /api/worktrees' "default"), "" when unset/unknown.
let defaultWorktree = '';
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
  loadFolder: (wt, path) => api.listFolder(wt, path),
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
  // Switching to the terminal: git may have run in it while it was not on screen.
  if (tabs.activeId()?.startsWith('term:')) scheduleCatchUp();
  // New files are not on disk yet and pinned tabs belong to the pin, not to the worktree's state: neither reopens.
  const open = tabs.openIds().filter((id) => !id.startsWith('new:') && !tabs.get(id)?.pinned);
  const active = open.includes(tabs.activeId()) ? tabs.activeId() : null;
  store.rememberWorktreeState(worktree, { expanded, tabs: open, active });
}

async function buildView(kind, path, tab) {
  const wt = worktree;  // captured: a pinned tab keeps its own worktree after a switch
  if (kind === 'new') return newFileView(wt, expanded[expanded.length - 1] ?? '', (dirty) => tab.markDirty(dirty));
  if (kind === 'help') return helpView();
  if (kind === 'plugins') return pluginsView(loadPlugins, togglePlugin);
  if (kind === 'settings') return settingsView();
  if (kind === 'notes') return notesView(() => api.listNotes(worktree), () => notes.add({ onWorktree: true }), (note) => notes.edit(note), worktree);
  if (kind === 'ai') return aiView(worktree);
  if (kind === 'term') return termView(path);
  if (kind === 'diff') {
    return diffAndEditorView(
      path,
      async () => diffView(await api.fileDiff(wt, path), path),
      async () => fileView(path, tab, wt),
      async () => blameView(await api.fileBlame(wt, path), path),
      () => loadFileInfo(wt, path),
    );
  }
  // A view that cycles through its own views (svg, a tabled binary) already has an info view in the cycle.
  const inner = await fileView(path, tab, wt);
  return inner.ownInfo ? inner : withInfo(inner, () => loadFileInfo(wt, path));
}

// The file's information with every note on it — with or without lines, left here or over MCP — at the end of
// the left column.
async function loadFileInfo(wt, path) {
  const [info, { notes: fileNotes }] = await Promise.all([api.fileInformation(wt, path), api.listNotes(wt)]);
  // The info view's git buttons act on this file (git ops when tracked, disk ops when not), then the tree follows.
  return infoView(info, fileNotes.filter((note) => note.path === path), { worktree: wt, path, tracked: info.tracked, onGit: () => scheduleCatchUp() });
}

async function fileView(path, tab, wt = worktree) {  // wt: a pinned tab keeps its own worktree after a switch
  const file = await api.readFile(wt, path);
  if (file.kind === 'text') {
    // A Markdown file with the runbook frontmatter opens as a runnable screen, not the plain editor.
    if (isMarkdown(path) && isRunbookMarkdown(file.text)) {
      return runbookFileView(wt, path, file, (dirty) => tab.markDirty(dirty), () => publisher.schedule(), (name, on) => tab.mark(name, on));
    }
    // An svg is text that also renders: preview first, then info, then the source (the editor, kept with changes).
    if (path.toLowerCase().endsWith('.svg')) {
      return svgView(
        path,
        () => renderedView(wt, path, 'image/svg+xml'),
        async () => {
          const info = await api.fileInformation(wt, path);
          return infoView(info, [], { worktree: wt, path, tracked: info.tracked, onGit: () => scheduleCatchUp() });
        },
        () => editorView(wt, path, file, (dirty) => tab.markDirty(dirty), () => publisher.schedule(), (name, on) => tab.mark(name, on)),
      );
    }
    return editorView(wt, path, file, (dirty) => tab.markDirty(dirty), () => publisher.schedule(), (name, on) => tab.mark(name, on));
  }
  if (file.kind === 'raw') return renderedView(wt, path, file.type);
  // A binary file a plugin tables (parquet): info, then the first rows as a table.
  if (file.table) return dataFileView(wt, path);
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
// staged is what is on screen; a refused save (a plugin found an error) stops here with the tab open. A new file
// has no path until saved: saving asks where it goes, and it is staged there.
async function stageAndClose() {
  const id = tabs.activeId();
  const tab = tabs.get(id);
  if (tree.view() !== 'changed' || !tab || (!tab.path && !tab.savedPath)) return;
  if (tab.isDirty() && !(await tab.save())) return;
  const path = tab.path ?? tab.savedPath();
  if (!path) return;
  try {
    await api.stageFile(worktree, path);
  } catch (error) {
    await ask(`Could not stage ${path}: ${error.message}`, [{ label: 'OK', value: 'ok' }]);
    return;
  }
  await tabs.close(id, { askFirst: false });
  await refresh();
  const next = nextToReview(lastChanges, path);
  if (!next) {
    // Review done: when only terminal tabs are left, detach them (as Ctrl+` does — the shell keeps running);
    // with no tabs open the action screen with the commit box shows.
    const rest = tabs.all();
    if (rest.length && rest.every((t) => t.id.startsWith('term:'))) {
      for (const t of rest) await tabs.close(t.id, { askFirst: false });
    }
    return;
  }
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

const PAGE_TITLES = { help: 'Help', plugins: 'Plugins', settings: 'Settings', notes: 'Notes', ai: 'Agent CLI' };

// A menu page (Plugins, Appearance, Code editor, Help) is not a tab: it opens as a page over the action screen,
// on top of the menu that opened it; its back button, a click outside or Escape returns to that menu.
async function showPage(kind) {
  const view = await buildView(kind, '', {});
  // The Agent CLI page is per worktree (its own agent session): say which one in the page's title.
  const name = kind === 'ai' ? `Agent CLI · ${worktree}` : PAGE_TITLES[kind];
  openSheet({ host: document.querySelector('.main'), name, content: view.element });
  view.onShow?.();
}

// A file, diff or terminal tab can be pinned (the pin button on its header): a pinned tab survives a worktree
// switch — showWorktree closes only unpinned tabs. The × and the action-screen shortcut still close it.
function addPinButton(tab, kind) {
  if (!['file', 'diff', 'term'].includes(kind)) return;
  const pin = element('button', { class: 'pin', type: 'button', 'aria-pressed': 'false',
    title: 'Pin: keep this tab open across worktree switches', 'aria-label': `Pin ${tab.title}` });
  pin.innerHTML = '<svg class="icon" aria-hidden="true"><use href="#icon-pin"/></svg>';
  pin.addEventListener('click', (event) => {
    event.stopPropagation();  // the header click would activate/cycle the tab
    tab.pinned = !tab.pinned;
    tab.header.classList.toggle('pinned', tab.pinned);
    pin.setAttribute('aria-pressed', String(tab.pinned));
    pin.title = tab.pinned ? 'Unpin: the tab closes again on a worktree switch' : 'Pin: keep this tab open across worktree switches';
    remember();
  });
  tab.header.append(pin);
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
  addPinButton(tab, kind);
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
  let closed = true;
  try {
    // Pinned tabs stay open across the switch; the rest are closed (a dirty one can refuse, aborting the switch).
    for (const tab of tabs.all()) {
      if (tab.pinned) continue;
      if (!(await tabs.close(tab.id))) {
        closed = false;
        break;
      }
    }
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
// Shortcuts too: settings.toml / settings.user.toml are re-read by the server on every request, but this page
// cached the combinations at load — refill them here, so editing the files needs no restart, just a focus.
async function catchUp() {
  if (!worktree || reloading) return;
  reloading = true;
  try {
    await refresh();
    await reloadShortcuts();
    for (const tab of tabs.all()) if (tab.reload) await tab.reload();
  } finally {
    reloading = false;
  }
}

// A catch-up asked for by an event or by another client (the MCP refresh tool), once a burst of them has settled.
let catchUpTimer = null;
function scheduleCatchUp() {
  if (!worktree) return;
  clearTimeout(catchUpTimer);
  catchUpTimer = setTimeout(() => catchUp().catch(() => {}), 300);
}

function fillPicker(worktrees, selected) {
  picker.replaceChildren(...worktrees.map((name) => new Option(name, name)));
  picker.value = worktrees.includes(selected) ? selected : worktrees[0];
}

async function rescan() {
  const before = [...picker.options].map((option) => option.value);
  const { worktrees, default: rescannedDefault } = await api.listWorktrees(true);
  if (rescannedDefault) defaultWorktree = rescannedDefault;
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
    const info = await api.worktreeInfo(worktree);
    renderWorktreeInfo(panel, { info, changes: lastChanges, mode: tree.view() });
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
  const { worktrees, default: worktreesDefault, version } = await api.listWorktrees();
  defaultWorktree = worktreesDefault || '';
  // No worktree pinned in the browser yet: fall back to the default_worktree setting, else the first.
  fillPicker(worktrees, store.lastWorktree() || defaultWorktree);
  picker.addEventListener('change', () => showWorktree(picker.value));
  // A right-click on selected text (editor or diff) opens the selection's menu; elsewhere the browser's own.
  document.getElementById('views').addEventListener('contextmenu', async (event) => {
    const tab = tabs.get(tabs.activeId());
    if (!tab?.selection?.()) return;
    event.preventDefault();
    openMenuAt(event.clientX, event.clientY, await actions.selectionMenu(tab));
  });
  await tree.setView(store.treeView());
  // The vendored menu's contract: a page item's `page` is a content function (here a placeholder); the real page
  // opens in `run`, async, and replaces it (showPage).
  attachMenu(worktreeTitle, () => [
    { label: 'Change the root', run: changeTheRoot,
      description: 'Choose another folder whose git checkouts become the worktrees. Kept in settings.user.toml.' },
    { label: 'Rescan the root for checkouts', run: rescan,
      description: 'Search the root folder again for git checkouts, so a clone or a worktree made since the start appears in the picker.' },
    { label: worktreeTitle.classList.contains('alert') ? 'Plugins (not all working)' : 'Plugins', page: () => element('div', { class: 'page' }), run: () => showPage('plugins'),
      description: 'Every plugin, on or off, whether it works, what it does, and their log.' },
    { label: 'Settings', page: () => element('div', { class: 'page' }), run: () => showPage('settings'),
      description: 'One page, pivot tabs on top: appearance (light/dark, accent colour, themes, fonts, notifications), behaviours, code editor addons, shortcuts. Each change applies at once.' },
    { label: 'Notes', page: () => element('div', { class: 'page' }), run: () => showPage('notes'),
      description: 'Every LLM note on this worktree, oldest first; click one to edit or delete it, the button leaves a new one.' },
    { label: 'Agent CLI', page: () => element('div', { class: 'page' }), run: () => showPage('ai'),
      description: 'A client for the agent CLI on this system (vibe/claude), run headlessly in this worktree — one run per question; answers land above, the footer box asks, follow-ups resume the stored session.' },
    '-',
    { label: 'Help', page: () => element('div', { class: 'page' }), run: () => showPage('help'),
      description: 'How everything works, and the other documents: quickstart, plugins, design, guidelines, open source.' },
    '-',
    { label: `Version ${version}`, run: () => window.open('https://github.com/fredericorecsky/lgp7-IDE/releases/latest', '_blank', 'noopener'),
      description: `This editor's version (__version__ in editor/__init__.py) — opens the latest release on GitHub.` },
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
  // A Markdown preview asks for a worktree file its link points to, for the code of a block to copy here (when the
  // sandboxed frame's own clipboard is refused), or for an LLM note on a text selection. Only our own preview
  // frames are heard; the frame's src names the worktree and file the note is about.
  window.addEventListener('message', (event) => {
    const frames = [...document.querySelectorAll('iframe.preview-frame')];
    const frame = frames.find((f) => f.contentWindow === event.source);
    if (!frame) return;
    if (event.data?.type === 'open' && typeof event.data.path === 'string') openTab('file', event.data.path);
    if (event.data?.type === 'copy' && typeof event.data.text === 'string') {
      copyText(event.data.text).then((ok) => toast('preview', ok ? 'code copied' : 'the browser refused the clipboard — select the code instead'));
    }
    if (event.data?.type === 'note' && typeof event.data.text === 'string' && event.data.text.trim()) {
      const src = new URL(frame.src, location.href).searchParams;
      notes.add({ from: { worktree: src.get('w') || undefined, path: src.get('path') || '', quote: event.data.text } });
    }
  });
  // A code block's copy button, on any page that shows Markdown (Help documents — the vendored codeblock
  // component). Runbook docs attach it themselves and stop propagation for their copy-tick.
  attachCodeblockCopy(document);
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
    notes: () => showPage('notes'),
    ai: () => showPage('ai'),
    stage_close: stageAndClose,
    // The action screen: close the worktree's tabs (a dirty one asks); the empty side then shows the actions
    // and the commit box. For a given worktree, combine with its [worktree_shortcuts] combination.
    actions: async () => { await tabs.closeAll(); },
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
    // Ctrl+Shift+1: jump to the default worktree (the default_worktree setting).
    default_worktree: () => {
      if (defaultWorktree) void switchToWorktree(defaultWorktree);
      else toast('shortcut', 'no default_worktree in the settings');
    },
  }, switchToWorktree);
  startEvents();  // the page's one SSE stream: all terminal output and the commands, on one connection
  listenForCommands(runCommand);
}

// A command from the server: a plugins' status change, a plugin's notification, or for the worktree on screen only, a file's new problems
// or a tab to open or close (from another client).
async function runCommand(command) {
  const { action, kind, path, worktree: target, title, text } = command;
  if (action === 'plugins') return refreshPlugins();
  if (action === 'notify') return toast(title, text);
  // A headless agent run (agent_permission "ask") wants to run a tool: yes/no only, answered to the parked call.
  if (action === 'agent_approve') {
    const yes = await ask(`The agent wants to run ${command.tool}:\n${command.input || ''}`, [
      { label: 'yes', value: 'yes', primary: true }, { label: 'no', value: 'no' },
    ]);
    await api.answerAgentApproval(command.id, yes === 'yes').catch(() => {});
    return;
  }
  if (action === 'notes') {
    showWorktreeInfo();
    // Open file tabs re-draw their gutter balls / note widgets. (The notes page is an app page, not a tab: it
    // subscribes to the same commands itself and leaves a removed note's detail — a deleted runbook's terminal
    // pane goes with it, the server killed the PTY.)
    for (const tab of tabs.all()) tab.refreshNotes?.(command);
    return;
  }
  if (target !== worktree) return;
  if (action === 'worktree') {
    // Only the worktree's facts changed, not its files: redraw the info panel, skip the catch-up.
    return showWorktreeInfo();
  }
  // Another client (the MCP refresh tool) says files changed behind the editor's back.
  if (action === 'refresh') return scheduleCatchUp();
  // A file's editor may be its own tab, or a diff tab switched to the file: both hear about it.
  const editors = [tabs.get(`file:${path}`), tabs.get(`diff:${path}`)].filter(Boolean);
  if (action === 'problems') return Promise.all(editors.map((tab) => tab.refreshProblems?.()));
  if (action === 'checked') return Promise.all(editors.map((tab) => tab.checked?.()));
  if (action === 'open') await openTab(kind, path);
  else if (action === 'close' && tabs.has(`${kind}:${path}`) && (await tabs.close(`${kind}:${path}`))) await refresh();
}

start();
