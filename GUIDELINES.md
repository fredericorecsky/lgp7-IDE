# LGP7 IDE — guidelines

What this is, and the rules every change keeps. Read before changing anything.

## What it is

A local code viewer and editor for one person: pick a worktree (a git checkout under the root), see its files
with their git changes on the left, open a file or a diff on the right. Edits are saved only when a tab is closed and
the save is confirmed. Merging, debugging, terminals and plugins are out of scope.

## Layers

One direction only: a client (the browser UI, the MCP client) calls the API, the API calls the services, the services touch the disk and git.

| Layer | Where | Does | Never |
|---|---|---|---|
| UI | `static/` (HTML, CSS, vanilla JS modules) | draws, keeps UI state (tree view, per-worktree folders and tabs) in localStorage | reads files or runs git; decides what is safe |
| MCP client | `editor/mcp.py` | JSON-RPC tools for any MCP client (an LLM tool or assistant): reads through the API, reads the shared view and notes, sends tab commands | writes files or git: no tool for save, new file, stage, commit |
| HTTP | `editor/server.py` | listens on 127.0.0.1, checks every request (host, origin, fetch site, header), routes, sets security headers, serves `static/` | holds business logic |
| API | `editor/api.py` | turns query parameters and bodies into service calls, and results into JSON or bytes | touches the disk or git directly |
| Services | `editor/worktrees.py`, `paths.py`, `tree.py`, `git.py`, `files.py`, `diff.py`, `markdown_render.py`, `session.py`, `languages.py`, `bus.py` | one job each | know about HTTP |
| Plugins | `editor/plugins.py` (the loop), `editor/plugin_api.py` (the contract), `plugins/`, `plugins_user/` (the user's own, git-ignored) | runs enabled plugins: `before_save` hooks inside the save, events from a queue; keeps their problems and status | stop a save or the server when a plugin fails; give plugins anything beyond `plugin_api` |
| Terminals | `editor/term.py` | one PTY per terminal tab (stdlib `pty`), cwd the worktree; output buffered and posted to the bus (`editor/bus.py` — the page's ONE SSE stream, GET /api/stream; a long poll per terminal would exhaust the browser's 6 HTTP/1.1 connections per host), input base64 PUTs, resize via TIOCSWINSZ; killed on tab close and on server stop | never expose beyond 127.0.0.1 + the X-Editor header (already the server's rule for all of /api); no WebSocket, plain JSON |
| Settings | `editor/settings.py`, `settings.toml` (commented defaults), `settings.user.toml` (local, git-ignored) | the root, scan depth, excluded folders, plain folders, the port, the plugins and their tables, the shortcuts | — |
| Database | `editor/db.py`, `lgp7-ide.db` (one per installation, git-ignored) | what survives a restart: today the LLM notes (latest 200); created on start | never in git or the `python -m editor.dist` tarball; the shared view and commands stay in memory |

- **The API is the contract between the server and any client.** The browser UI is one client; a GTK or terminal
  client must work against the same endpoints unchanged. So the API answers plain data (JSON: names, paths, text,
  versions, structured diff rows), never markup for one UI. The only browser-shaped answers are `/raw` (a file's
  bytes) and `/preview/markdown` (an HTML page), and any client can use those. Client state (open folders, tabs)
  stays in the client; a client may also **publish** it to the shared session (`session.py`: the view and tab
  commands, in memory only; the notes, persisted in the installation's database `editor/db.py` → `lgp7-ide.db`), so
  another client can read it. The UI publishes what it shows (worktree, tabs,
  selection, unsaved text); the MCP client reads it and asks the UI to open or close tabs.
- Worktrees: every git checkout under the root, `max_depth` folders deep at most, never inside `exclude`; then the
  plain folders `directories` lists (existing, under the root, no symlink, never under `exclude`). A plain folder
  has no git: its status is no branch and no changes, so nothing to diff, stage or commit. They
  are searched at start and on request (`/api/worktrees?refresh=1`), not on every call.
- One function, one thing. A function that grows a second job is split.
- Clear API: every endpoint is listed in `editor/api.py`'s docstring with its parameters and answer.
- Errors are exceptions from the services (`PathRefused`, `NotText`, `VersionConflict`, `GitError`), mapped to
  status codes in one place in the server. Fail fast: no default for something that must be there.
- Python standard library first. A dependency only when the standard library cannot do it (today: `markdown`).
- JS: vanilla ES modules, no framework, no build step. Each module one part of the page.

## Security is king

- The server binds to **127.0.0.1** only; the host is not a setting.
- Every request: the `Host` header must be `127.0.0.1:<port>` or `localhost:<port>` (DNS rebinding); a
  `Sec-Fetch-Site` other than `same-origin` or `none` is refused; an `Origin`, when sent, must be ours.
- Every `/api/` call carries the header `X-Editor: 1`, which another site cannot send without a CORS preflight we
  never answer. Writes are `PUT` and need it too.
- Paths come from the browser as a worktree name plus a relative path, and are resolved by `paths.py` only: the
  worktree must be one the root lists, the resolved path must stay inside it (symlinks included), and nothing
  under `.git` is ever read or written.
- Writes replace an existing file, atomically, and only if it did not change since it was read (version); or
  create a new file (and its folders) that does not exist yet, never overwriting one.
- Git runs as a list of arguments (never a shell), with a timeout, without optional locks and without prompts.
- Git writes two things only: staging a single file (`git add` with a literal path, never a pattern) and
  committing what is staged (the user's identity and hooks, message on stdin). No push, amend, reset, checkout or
  anything else that rewrites history or the working copy.
- `/mcp` is for MCP clients only: the right `Host`, no `Origin` or `Sec-Fetch-Site` (no browser), and the bearer
  token from `.mcp-token` (made once, mode 600, gitignored), compared in constant time. POST only, no event stream.
- Every response: a strict Content-Security-Policy (no inline scripts or styles, no external hosts),
  `nosniff`, no referrer, no caching of API answers. Raw files are served only for an allowlist of types, under a
  sandboxing CSP.
- Markdown previews render in an iframe sandboxed without an origin (`allow-scripts` only): it cannot reach the
  API, and the browser marks its requests cross-site, so the server refuses them. The page therefore carries its
  CSS and scripts inline (`static/preview/`), and its CSP allows only scripts with the page's nonce (the link
  script; Mermaid when the file has a diagram), inline styles, `data:` images and no connections. The frame's one
  way out is `postMessage` of a worktree path, which the app opens as a tab; links leaving the worktree (web links)
  are plain text.
- No internet: every library is vendored in `static/vendor/` (`make vendor`, with checksums) — CodeMirror's core,
  modes, themes and addons alike; nothing loads from another host at run time. A new library is checked before it is vendored: a release at least two weeks old, the
  registry's hash, its code searched for network calls and eval, the advisories read.

## How it runs

- A Python venv: `.venv` by default (`make venv` creates it with uv); `make run` and `make test` use it, or the
  active venv when there is one. A git-ignored `local.mk` may put it, and the plugins' venv, elsewhere.
- `make run` starts it in the background and prints the URL; `make stop` stops it; `make test` runs the tests.
  With Chromium or Chrome installed, `make run` opens the editor as one window of its own (`--app`) on a dedicated
  browser profile (`--user-data-dir` under the OS's data home, never in the repo): no cookies, storage or extensions
  shared with the main browser. Without one, the default browser gets a tab.
- Not Docker.

## UI

- Two columns: left the options (worktree, files), right the open tabs. On a narrow screen the left column goes
  on top.
- One tree for files and git changes. View **All**: every file, changed ones marked (M, A, U, and a dot on folders
  holding one; green once fully staged); a click opens the file. View **Changed**: only the changed files, deleted ones struck through;
  a click opens the diff, or the file when it is new (added, untracked).
- A section's title opens its menu, to the right of the title (Worktree: rescan, plugins, appearance, code editor,
  shortcuts, notes, help; Files: the view, refresh). Worktree → Code editor lists the vendored CodeMirror addons with on/off switches
  kept in the browser (localStorage, like the tabs); enabling one applies to the open editors at once through the
  options CodeMirror takes live. A menu page (Plugins, Appearance, Code editor, Notes, Help) is not a tab: it opens as a
  page over the action screen, above the menu that opened it; the back button, a click outside or Escape returns
  to that menu. Appearance (editor theme per OS mode, code font and size) is the settings' `[appearance]` table: the
  server writes it to `settings.user.toml` (only that table), it applies without a restart, and only listed
  choices are accepted. Themes: the vendored CodeMirror ones and the editor's own (`static/themes.css`); fonts:
  vendored in `static/vendor/fonts` (`static/fonts.css`, licences beside them) or local.
  Menus hold application options only; server settings are edited by hand in `settings.user.toml` — except the
  tables the Appearance and Shortcuts pages write themselves. The names of
  the screens and how they stack (side panel, tab bar, action screen, menu page, app page, dialog, toast) are
  documented in `DESIGN.md`.
- Keyboard shortcuts are the settings' `[shortcuts]` table (`editor/shortcuts.py`, `static/js/shortcuts.js‎`:
  configurable in `settings.user.toml`, each one doing exactly what its mouse action does). The
  `[worktree_shortcuts]` table maps a combination to a worktree name (`"Alt+P" = "git.frederico.me/editor"`): the key
  switches the picker to it, with a notification when no such worktree is under the root. Both live in
  `settings.user.toml` — per installation, not per scanned root, so changing the root keeps them. Worktree →
  Shortcuts edits both tables (`PUT /api/shortcut`, `PUT /api/worktree-shortcut`, written per key by
  `settings.write_table_key`); the page reloads the bindings at once (`reloadShortcuts`), no page reload.
- Switching worktree remembers, per worktree, the open folders and the open tabs.
- A tab shows a file (CodeMirror, with syntax highlighting), a diff (HEAD against the working copy), or what the
  browser renders itself (images, PDF, audio, video). Markdown opens beside its preview — which side, the
  `[appearance]` `preview_side` setting ("right" default, "left" to flip the split) — and a click on its active
  tab cycles split, preview only, file only; a link to another file
  of the worktree opens it as a tab, `#anchors` scroll, Mermaid blocks render as diagrams.
- No save button: closing a tab with changes asks whether to save. Leaving the page with unsaved tabs warns.
- Coming back to the page refreshes the tree and reloads open file tabs changed on disk. A tab with unsaved changes
  (or a save refused because the file changed) asks: keep mine (not asked again for that version), save mine as a
  new file, or load the new text.
- File tabs fold code from the gutter beside the line numbers (click the marker, or Ctrl-Q at the cursor); the
  vendored CodeMirror fold addons decide what folds: braces/brackets/parentheses, indentation, Markdown headings,
  comment runs.
- A click on the active diff tab cycles diff, the file's editor, blame; the editor keeps its unsaved changes. A
  file tab ends its cycle with `info`: general facts from `editor/fileinfo.py` on the left, plugins' `file_info`
  sections on the right (`GET /api/file-info`).
- Closing a diff with its close button, when the file has changes, offers Close, Stage, Commit… (that file alone,
  `git commit --only`), Stash (that file only) and Revert (to HEAD, confirmed; not for new files). In change mode,
  closing a new file offers Close, Stage and Commit….
- The action screen's information panel follows the mode, with **User details** (git's author/committer name and
  email for the worktree) and, for a git worktree, **Worktree** (main, or linked with the main's name/path) above
  everything in both: regular (All files) shows the branch, the pull request
  and the last LLM notes; change (Changed only) shows the worktree's metadata (`GET /api/worktree`: kind,
  main_worktree, branch, upstream, pull request from plugins, last commits, user) and change counts. The files-view indicator on the
  action screen is clickable, as the Files menu and the shortcut are. Delete… (All files view) needs Recursive for
  a folder.
  The action screen's two columns (actions, information panel) share the row in a 4:3 ratio and shrink evenly on a
  narrower window; when they no longer fit, they stack with the information panel on top. Switching worktree closes
  diffs without asking. Closing any tab by its button refreshes the tree.
- With no tab open, the right side is the action screen: the available actions from `static/js/actions.js`
  (New file, New folder, Delete… in All files), and, only in Changed only, the git actions — Stage tracked
  changes, Stage all — plus, when everything is staged, a **Commit** box (message, Cmd/Ctrl+Enter).
  New actions go in `actions.js`, with when they are available. **Terminal** opens a terminal tab
  (`termView` in `static/js/term.js`, xterm.js vendored, `onClose` kills the PTY also on worktree switch).
- A right-click on selected text opens the selection menu, also from `actions.js` (LLM note), then the plugins'
  actions for the file (`GET /api/actions`, `PUT /api/action`): their text replaces the editor's as an undoable
  edit, never written by the plugin.
- **LLM note** (for whatever LLM is connected over MCP): from the selection menu (selected lines of a file or a diff; on a diff it quotes `-`/`+`
  lines and is marked `on: diff`) or the information panel (on the worktree). The panel lists, edits and deletes
  them; Worktree → Notes lists all of the worktree's notes as an app page (not a tab), each clickable to edit or
  delete, with an add button.
- Components (`static/js/components/`): every dialog is a `modal.js` modal (`openModal`, `ask`), built when it
  opens; menus are `menu.js`. No dialog markup in `index.html`.
- **Help** (Worktree menu) opens `docs/help.md` as a page over the action screen (not a tab, not remembered per
  worktree). It explains the
  behaviour that is not obvious: a UI change updates it in the same commit. `docs/` holds the editor's own
  documents; `tests/fixtures/preview-check.md` is the Markdown preview's check page (links, anchors, Mermaid),
  rendered by the tests and worth opening in the editor after a preview change.
- The MCP client can open and close tabs, only in the worktree on screen; closing a tab with unsaved changes still
  asks the user.
