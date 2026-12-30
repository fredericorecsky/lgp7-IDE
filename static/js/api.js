// The only module that talks to the server. Every call carries X-Editor, which the server requires.

const HEADERS = { 'X-Editor': '1' };

// details: the whole error answer, e.g. {error, problems} when plugins refuse a save.
export class ApiError extends Error {
  constructor(status, message, details = {}) {
    super(message);
    this.status = status;
    this.details = details;
  }
}

async function call(method, path, params, body) {
  const url = `${path}?${new URLSearchParams(params)}`;
  const options = { method, headers: { ...HEADERS } };
  if (body !== undefined) {
    options.headers['Content-Type'] = 'application/json';
    options.body = JSON.stringify(body);
  }
  const response = await fetch(url, options);
  const payload = await response.json();
  if (!response.ok) throw new ApiError(response.status, payload.error, payload);
  return payload;
}

export const listWorktrees = (refresh = false) => call('GET', '/api/worktrees', refresh ? { refresh: '1' } : {});
export const listFolder = (worktree, path) => call('GET', '/api/tree', { w: worktree, path });
export const gitStatus = (worktree) => call('GET', '/api/status', { w: worktree });
export const readFile = (worktree, path, text = false) => call('GET', '/api/file', { w: worktree, path, ...(text ? { text: '1' } : {}) });
export const saveFile = (worktree, path, text, version) => call('PUT', '/api/file', { w: worktree, path }, { text, version });
export const fileDiff = (worktree, path) => call('GET', '/api/diff', { w: worktree, path });
export const stageFile = (worktree, path) => call('PUT', '/api/stage', { w: worktree, path });
export const stageTracked = (worktree) => call('PUT', '/api/stage-tracked', { w: worktree });
export const stageAll = (worktree) => call('PUT', '/api/stage-all', { w: worktree });
export const revertFile = (worktree, path) => call('PUT', '/api/revert', { w: worktree, path });
export const stashFile = (worktree, path) => call('PUT', '/api/stash', { w: worktree, path });
export const gitRm = (worktree, path) => call('PUT', '/api/git-rm', { w: worktree, path });
export const gitIgnore = (worktree, path) => call('PUT', '/api/git-ignore', { w: worktree, path });
export const gitMv = (worktree, path, to) => call('PUT', '/api/git-mv', { w: worktree, path, to });
export const worktreeInfo = (worktree) => call('GET', '/api/worktree', { w: worktree });
export const createFolder = (worktree, path) => call('PUT', '/api/new-folder', { w: worktree, path });
export const deletePath = (worktree, path, recursive) => call('PUT', '/api/delete', { w: worktree, path, recursive: recursive ? '1' : '0' });
export const createFile = (worktree, path, text) => call('PUT', '/api/new-file', { w: worktree, path }, { text });
export const sendChanged = (worktree, path, text) => call('PUT', '/api/changed', { w: worktree, path }, { text });
// only: [paths] commits just those (as staged), leaving anything else staged.
export const commit = (worktree, message, only) => call('PUT', '/api/commit', { w: worktree }, { message, only });
// Sharing with other clients (the MCP client): what this page shows, notes, and the commands it is sent.
export const publishView = (view) => call('PUT', '/api/view', {}, view);
export const leaveNote = (note) => call('PUT', '/api/notes', {}, note);
// Summaries (id, type, placement, title/preview, state, updated, a runbook's steps as n/done) — the light list.
export const listNotes = (worktree, ids = null, types = null) =>
  call('GET', '/api/notes', { w: worktree, ...(ids ? { ids } : {}), ...(types ? { types } : {}) });
// One note in full (text, and a runbook's steps with command/result) — fetched when the note is opened/shown.
export const getNote = (id) => call('GET', '/api/note', { id });
export const editNote = (id, fields) => call('PUT', '/api/note', { id }, fields);
export const noteStep = (id, step, fields) => call('PUT', '/api/note-step', { id }, { step, ...fields });
// A runbook's variable values (the vars form); save: true also rewrites the Markdown's vars: block.
export const noteVars = (id, values, save = false) => call('PUT', '/api/note-vars', { id }, { values, save });
export const deleteNote = (id) => call('PUT', '/api/note-delete', { id });
// A context note closes with its state (open/done), not by deletion.
export const setNoteState = (id, state) => call('PUT', '/api/note-state', { id }, { state });
export const waitForCommands = (after) => call('GET', '/api/commands', { after });
// Plugins: a file's problems, and every plugin's status.
export const fileProblems = (worktree, path) => call('GET', '/api/problems', { w: worktree, path });
export const listPlugins = () => call('GET', '/api/plugins', {});
// Turn a shipped plugin on or off: now, and in settings.user.toml.
export const setPlugin = (name, enabled) => call('PUT', '/api/plugins', {}, { name, enabled });
export const getAppearance = () => call('GET', '/api/appearance', {});
export const setAppearance = (changes) => call('PUT', '/api/appearance', {}, changes);
export const getAgentSettings = () => call('GET', '/api/agent-settings', {});
export const setAgentSettings = (changes) => call('PUT', '/api/agent-settings', {}, changes);
export const getShortcuts = () => call('GET', '/api/shortcuts', {});
// Written by the Shortcuts page into settings.user.toml: one [shortcuts] key, one [worktree_shortcuts] key.
export const putShortcut = (action, shortcut) => call('PUT', '/api/shortcut', {}, { action, shortcut });
export const putWorktreeShortcut = (combination, name, old) => call('PUT', '/api/worktree-shortcut', {}, { combination, name, old });
// The worktree's terminal: one per worktree — spawn attaches to the running one, else starts a shell in a PTY.
// fresh: a terminal of its own (a runbook's), never shared. A terminal outlives its tab (closing the tab only
// detaches; killTerm ends it). Input and output are base64; output is a long poll.
export const spawnTerm = (worktree, fresh = false) => call('PUT', '/api/term', {}, { worktree, ...(fresh ? { fresh: 1 } : {}) });
export const killTerm = (id) => call('PUT', '/api/term/kill', {}, { id });
// A runbook's terminal persists: the note's while the note exists (mapped in the db, killed on clear), a file's
// while the server runs (per worktree+path). Attach returns the existing live one, else spawns and maps it.
export const noteTerm = (worktree, noteId) => call('PUT', '/api/note-term', {}, { worktree, note_id: noteId });
export const fileTerm = (worktree, path) => call('PUT', '/api/file-term', {}, { worktree, path });
export const termInfo = (id) => call('GET', '/api/term/info', { id });
export const termInput = (id, data) => call('PUT', '/api/term/input', {}, { id, data });
// Bracketed-paste into a terminal (nothing runs until Enter). With note+step (or worktree+path+step) the next
// command that finishes there is captured as that step's result.
export const termPaste = (id, body) => call('PUT', '/api/term/paste', {}, { id, ...body });
export const termOutput = (id, after, wait = null) => call('GET', '/api/term/output', { id, after, ...(wait === null ? {} : { wait }) });
export const termResize = (id, cols, rows) => call('PUT', '/api/term/resize', {}, { id, cols, rows });
// The first run: whether settings.user.toml exists, the folders to choose from, and the choice.
export const getSetup = () => call('GET', '/api/setup', {});
export const setupFolders = (path) => call('GET', '/api/setup/folders', { path });
export const saveSetup = (root) => call('PUT', '/api/setup', {}, { root });
// Another root for the worktrees (Worktree → Change the root).
export const changeRoot = (root) => call('PUT', '/api/root', {}, { root });
export const fileBlame = (worktree, path) => call('GET', '/api/blame', { w: worktree, path });
export const fileInformation = (worktree, path) => call('GET', '/api/file-info', { w: worktree, path });
// A tabled file's first rows (parquet): the data view of its tab.
export const fileTable = (worktree, path, limit = 200) => call('GET', '/api/table', { w: worktree, path, limit });
export const listActions = (worktree, path) => call('GET', '/api/actions', { w: worktree, path });
export const runAction = (worktree, path, body) => call('PUT', '/api/action', { w: worktree, path }, body);

// Addresses the browser loads by itself (img, iframe): no header possible, the server checks them by site.
export const rawUrl = (worktree, path) => `/raw?${new URLSearchParams({ w: worktree, path })}`;
export const markdownPreviewUrl = (worktree, path) => `/preview/markdown?${new URLSearchParams({ w: worktree, path })}`;
// One of the editor's own documents (help, quickstart, plugins, design, guidelines), as HTML for the page.
export const getDoc = (name) => call('GET', '/api/doc', { name });
// Worktree → Agent CLI: one headless run of the agent harness CLI in the worktree. {worktree, prompt, skill?, resume?}
// (the run always auto-approves — headless has no approval dialog)
export const runAgent = (body) => call('POST', '/api/agent/run', {}, body);
// The page's yes/no answer to one agent permission prompt (the "ask" permission mode's modal).
export const answerAgentApproval = (id, allow) => call('PUT', '/api/agent/approve', {}, { id, allow });
