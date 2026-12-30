# LGP7 IDE — help

LGP7 IDE is an opinionated IDE built around one workflow: pick a worktree, read and change its files, review what
git sees changed, stage it one file at a time, commit. It is made for a calm pace and takes turns with other tools:
write and version here, run and debug in a terminal or the tool you prefer, then come back to read the result. It
does not run code, on purpose.

It is also made to sit beside an LLM harness, over MCP: a passive companion that keeps what is on screen and the
notes left for the model, and answers when asked ([MCP](mcp.md)).

More: [Quickstart](../QUICKSTART.md) (install and run) · [Plugins](plugins.md) (what they do, writing one) ·
[MCP](mcp.md) (the model's side) ·
[Design](../DESIGN.md) (the interface and its look) · [Guidelines](../GUIDELINES.md) (the code's rules) ·
[Open source](opensource.md) (every vendored component and its licence, and a thank-you).

[First run](#first-run) · [Layout](#layout) · [Menus](#menus) · [File tree](#file-tree) · [Tabs](#tabs) · [Saving](#saving) ·
[Changes on disk](#changes-on-disk) · [Diffs](#diffs) · [Markdown](#markdown) · [Action screen](#action-screen) ·
[Selection menu](#selection-menu) ·
[Plugins](#plugins) · [LLM notes](#llm-notes) · [MCP](#mcp) · [Shortcuts](#shortcuts) · [Display](#display)

## First run

Without `settings.user.toml` next to the editor, the page asks for the folder holding the git checkouts (browse,
or type a path and press Enter) and writes the file with it as `roots`. Nothing is searched before. Deleting the
file asks again. Worktree → Change the root asks the same question later: the chosen folder becomes the first of
`roots`, and the page starts over on its worktrees (with unsaved tabs, it asks to save or close them first).

## Layout

Left column: worktree picker and file tree. Right column: open tabs. With no tab open, the right column is the
action screen.

## Menus

Section titles open their menus, as a page over the right column: the title's name, then its items, and beside them
what the item under the pointer (or the keyboard focus) does. A choice, a click beside the items or Escape closes
it; a toggle flips in place. The selection menu (a right-click) stays small, beside the pointer. Choosing **Plugins**,
**Settings**, **Notes**, **Agent CLI** or **Help** opens that page over the action screen too — above the menu, not as a
tab: its **←** back button, a click outside or Escape returns to the menu, and another click outside to the action
screen.

| Title | Items |
|---|---|
| Worktree | Change the root; Rescan the root for checkouts; Plugins; Settings; Notes; Agent CLI; Help |
| Files | All files; Changed only; Refresh; Notify on switch (a toggle). Under its name: the shortcut that switches the view |

Server settings (root, scan depth, port, plain folders, plugins, shortcuts) live in `settings.toml`, overridden
by `settings.user.toml`, and take effect on restart. Beside them, git-ignored, the editor keeps its own SQLite file
`lgp7-ide.db` — one per installation — where what survives a restart is stored (today the LLM notes and the agent session ids).

## File tree

The picker lists every git checkout under the root, down to the configured depth and skipping excluded folders,
and the plain folders listed in the settings. A new checkout appears after Worktree → Rescan, which says in a
notification what the scan found (how many worktrees, any new or gone).

| View | Shows | Click opens |
|---|---|---|
| All files | every file | the file |
| Changed only | changed files; deleted ones struck through | the diff; a new file (`A`, `U`) opens as the file |

Marks: `M` modified, `A` added, `U` untracked; green when fully staged; a dot on a folder containing changes.
Files and folders git ignores (`.gitignore`) show dimmed and in italics, "ignored by git" on hover.
Plain folders have no marks.

The tree refreshes when the page regains focus, when a tab is closed by its button, and on Files → Refresh.

## Tabs

- Open folders, open tabs and the active tab are stored per worktree, in the browser. Switching worktree closes
  the current tabs and restores the other worktree's set; cancelling a save prompt aborts the switch.
- New file tabs are not restored.
- The close button (×) sits at the left of each tab.
- A click on an inactive tab activates it. A click on the active tab cycles its views:

  | Tab | Cycle |
  |---|---|
  | file, image, PDF | the file → `info` |
  | SVG | `preview` (rendered) → `info` → `file` (the source) |
  | a tabled binary (parquet) | `info` → `data` (the first 200 rows as a table) |
  | Markdown | split → `preview` → `file` → `info` |
  | diff | `diff` → `edit` → `blame` |
  | terminal | the shell → `info` (the connection's facts) |

- `info` shows a spinner while the information is gathered (Docker, ruff and PyPI take a moment), then the
  file's information in two columns. Left, for any file: the file system (path, language, size,
  `file`'s type, permissions, modified/changed/accessed/created, link target), the text (lines, words,
  characters, longest line, newline, indentation) or the first bytes of a binary file, and git (status,
  tracked, last commit and its author, commit count, authors). Right: the problems plugins found, then what each
  plugin knows of this kind of file (see [Plugins](#plugins)).
- Frame on the tab and its view:

  | Frame | Meaning |
  |---|---|
  | blue | unsaved changes, typing |
  | light gray | 2 s without typing: the plugins check is pending; blue again once it finds no error |
  | light red | a plugin reports an error in the file (saved or not) |

- Code folds in the gutter beside the line numbers: click the marker to fold a block, click again to unfold;
  **Ctrl-Q** folds at the cursor. Braces, brackets and parentheses fold in brace languages, indented blocks by
  indentation, Markdown at its headings, comment runs as one.

## Saving

- There is no save button. Closing a tab with changes prompts: Cancel, Don't save, Save.
- Leaving or reloading the page with unsaved tabs triggers the browser's warning.
- A save is refused when the file changed on disk after it was loaded (see below), or when a plugin finds an
  error (see [Plugins](#plugins)).

## Changes on disk

When the page regains focus, every open file tab is compared with the disk.

| Tab state | Result |
|---|---|
| no unsaved changes | new content loaded; cursor and scroll kept |
| unsaved changes | prompt: Keep mine, Save mine as…, Load new |

- Keep mine: no change; the prompt does not repeat for the same disk version.
- Save mine as…: the tab's content is written to a new file (existing paths refused), then the new content is
  loaded.
- Load new: unsaved changes are discarded.
- A save refused because of a disk change shows the same prompt.
- Deleted or no-longer-text files are left as they are. Diff tabs are not reloaded.

## Diffs

- Side by side: HEAD left, working copy right. Long unchanged runs are folded.
- A click on the active diff tab cycles its views: `diff` → `edit` (the file's editor) → `blame` → `diff`. Unsaved
  edits are kept across switches; the diff and the blame are fetched again each time they show, so they follow
  the file as saved.
- Blame: each line with the commit that last changed it (short hash, date, author, subject; the subject in full
  on hover), shown once per run of lines; lines not committed yet say so. Files git does not track have none.
- Closing a diff by its button, while the file has changes, prompts:

  | Choice | Does |
  |---|---|
  | Cancel | keeps the tab open |
  | Close | closes it, changes untouched |
  | Stage | `git add` of that file, then closes (shown when it has unstaged changes) |
  | Commit… | asks a message, stages the file and commits it alone (`git commit --only`): anything else staged stays staged |
  | Stash | `git stash push` of that file only, message `editor: <path>`; the file returns to HEAD |
  | Revert… | the file back to HEAD, staged and unstaged changes lost; asks to confirm (not for new files) |

  Stage and Commit save unsaved edits first, so what is staged is what is on screen. After Stash or Revert the
  tab closes without asking about unsaved edits. The stash stack belongs to the repository: every worktree of
  it sees the entry.
- In change mode, closing a new file (untracked, or added but never committed) prompts: Cancel, Close, Stage,
  Commit… (the same as above).
- Switching worktree closes diffs without prompting.

## Markdown

- Opens split: editor and preview side by side — preview on the right by default, on the left with
  Settings → appearance → Preview side → Left. A click on the active tab cycles split → preview → file; the tab label
  shows `preview` or `file`.
- The preview renders the saved file, not unsaved edits. It refreshes on save and on reload.
- Front matter is shown as a key/value table.
- Links to files in the worktree open as tabs; `#anchors` scroll; links outside the worktree are rendered as
  plain text. Images are not displayed.
- Mermaid code blocks render as diagrams; a broken block shows its error without affecting the others. A page to
  try them: `tests/fixtures/preview-check.md`.
- Every code block has a **copy** button (top right) that copies the block's code; the same button is on the code
  blocks of the Help documents.

## Action screen

With no tab open, the right column lists the actions available for the worktree. Above them, a quiet indicator
names the files view: *all files* or *changed only* — click either name (or Files menu, or the shortcut) to
switch, the current one brighter.

| Action | Shown | Does |
|---|---|---|
| New file | always | an empty tab; on close, a folder picker (starting at the last opened folder) asks for the path; existing paths are refused |
| New folder | always | a folder picker and a name (`a/b` creates both); existing paths are refused |
| Terminal | always | a shell in the worktree, in a terminal tab — see [Terminal](#terminal) |
| Delete… | All files view | pick a file (click it) or a folder (open it); a folder needs **Recursive** on; a link is deleted, never what it points to; the worktree itself cannot be picked |
| Stage tracked changes | Changed only; tracked files have unstaged changes | `git add -u`: edits and removals; untracked files stay out |
| Stage all (with new files) | Changed only; anything is unstaged or untracked | `git add --all`: edits, removals and new files; ignored files stay out |
| Commit box | Changed only; there are changes and all are staged | Cmd/Ctrl+Enter commits; git hooks run; the tree then returns to All files |

Beside the actions, the information panel changes with the mode. Above everything, in both modes, a **User
details** section shows the name, email, committer name and committer email git would use for a commit in the
worktree (from its config and the environment). For a git worktree, a **Worktree** section right under it says
whether it is the repository's main worktree or a linked one (`git worktree add`) — and for a linked one, where
the main worktree is (its name under the root, or its path when outside).

| Mode | Shows (under User details) |
|---|---|
| Regular (All files) | the branch, the pull request in one line, the last 3 LLM notes (a click edits or deletes one; with none, **Add a note** leaves one on the worktree) |
| Change (Changed only) | the branch, the remote branch with commits ahead and behind (as last fetched; nothing is fetched), the pull request (link, state, review, checks), counts of changed, staged and untracked files, the last 3 commits |

The actions and the information panel share the row, the actions' side wider (about 4:3). On a narrower window the
two shrink evenly and stay side by side; when they no longer fit, they stack with the information panel —
**User details** first — on top.

## Selection menu

A right-click on selected text, in an editor or a diff, opens the selection menu: **LLM note**, then, in an
editor, the actions plugins offer for the file (e.g. **Ruff: fix the selection**: ruff's safe fixes on the
selected lines only). An action changes the text in the editor, unsaved and undoable; nothing is written until
a save. Without a selection the browser's own menu opens.

## Plugins

Server-side checks and formatters enabled in the settings; reference: `docs/plugins.md`.

- On save, plugins may refuse it: the file is not written, a prompt lists the problems, the cursor goes to the
  first, and the tab stays unsaved. A formatter may change the text: the tab shows what was saved.
- While typing: 3 seconds after the last keystroke, the unsaved text is sent to the plugins (nothing is
  written), and their problems update. An error turns the tab's frame light red.
- Problems show as a wavy underline and a tinted line (red: error, amber: warning); hover the underline for the message
  and the plugin's name. They also arrive after other events (for example, after a save).
- `github` adds the pull request of the branch to the worktree's metadata, using `gh`.
- In a file's `info` view: `python_syntax` (syntax, classes, functions, imports, docstring), `images` (PNG, GIF,
  JPEG: size, depth, colours, frames, EXIF with camera, exposure, dates, GPS), `pdf` (pdfinfo's fields: pages,
  page size, dates, producer, encryption), `certificates` (every PEM block or a DER file, PKCS #7 bundles included: subject, issuer,
  serial, validity and days left, key algorithm, size and curve, signature algorithm, every extension, SHA-256
  fingerprint, OpenSSL's full text; a CSR's self-signature check; of a private key only public facts), `web`
  (CSS rules, selectors, custom properties, colours; JS functions, classes, imports, exports), `terraform`
  (syntax and `terraform fmt` while typing; blocks, providers; a lock file's providers), `terraform_plan` (a saved
  plan or its text: summary and each resource's action, never values), `dockerfile` (instructions, stages, ports,
  user; on this machine: recent builds, their images and containers, base images), `compose` (validity,
  services, networks, volumes; never environments; whether the project runs, container by container), `sql`
  (PostgreSQL 18 syntax while typing and on save; statements; needs `uv sync --project plugins`), `ruff` (with the
  worktree's ruff configuration: violations underlined in amber on changed lines, a summary by rule, whether
  `ruff format` would change the file), `makefile` (targets with their descriptions, prerequisites
  and commands; the default goal), `ssh_keys` (SSH and PGP keys, SSH certificates, authorized_keys and
  known_hosts: fingerprints, validity, principals; never key material), `archives` (zip, jar, wheel, tar, gz:
  what they hold, without extracting), `numpy_files` and `parquet` (arrays and tables described from their
  headers, nothing loaded), `csv_files`, `json_files`, `xml_files` (WSDL services, endpoints and operations; XSD
  elements and types), `yaml_lint` (yamllint while typing), `dependencies` (requirements files and `pyproject.toml`: each package's
  latest version and its age, and the known vulnerabilities of exact pins with the versions that fix them, from
  PyPI's public data).
- Text with terminal colours (a saved plan's output, a log) shows its colours, with the colour codes hidden.
- A red dot on the Worktree title: a plugin is not working (missing tool, error, timeout). Worktree → Plugins opens
  the plugins page over the action screen — not a tab: the title **Plugins**, then a pivot with **plugins** and
  **log**. The plugins tab lists every plugin that comes with the editor, each with a toggle (on, off) and, when
  on, `[ok]` or `[fail]` with why it fails; a click on a plugin's name shows what it does (its description) and its
  own log lines under the list. A toggle loads or drops the plugin at once and stores the list as
  `[plugins] enabled` in `settings.user.toml`. The log tab shows the plugins' log since the editor started (loads,
  checks, status changes, failures, their own messages).
  The page asks again each time it shows. A plugin that is not working never blocks a save.

## Terminal

**Terminal** on the action screen opens a shell in a terminal tab, running in the worktree's directory. The frontend
is xterm.js (vendored, MIT, loaded on first use); the backend is a PTY from Python's stdlib (`editor/term.py`), with
input as PUTs and output on the page's ONE SSE stream (`GET /api/stream`, fanned out by the bus in
`editor/bus.py`) that carries all terminals and the session commands together — HTTP/1.1 allows only six
connections per host, so a long poll per terminal would queue every other request behind it. The editor only listens on 127.0.0.1 and every API
request carries its header, so the terminal is reachable from this machine's browser and nothing else.

- `TERM=xterm-256color` and `COLORTERM=truecolor` are set, and resizes are propagated (`TIOCSWINSZ`), so vim, less
  and **tmux** work in it. The terminal takes the code font and size from Settings → appearance; **Alt+R** (`term_wrap`) toggles
  word wrap in the active terminal tab.
- There is **one terminal per worktree**: opening the terminal anywhere (the action, **Ctrl+``** / `term_show`)
  attaches to the one already running there instead of starting another. Closing the tab only detaches — the shell
  keeps running, also across a worktree switch and a page reload; when it exits, the next open starts a new one. Run
  **tmux** inside it for more than one session. A click on the active terminal tab cycles to an `info` view of the
  connection (id, pid, working folder, size, environment, machine) and back. When the editor stops, its
  terminals are killed.
- Run your harnesses here: `vibe`, `claude`, anything.

## LLM notes

An LLM note attaches a remark to lines of a file, a file, or the worktree, for whatever LLM is connected over
[MCP](#mcp).

- Left from the [selection menu](#selection-menu) (on the selected lines of a file or a diff, or on text selected
  in a file's `info` view, quoted and marked `on: info`), or from the information panel (on the worktree). Cmd/Ctrl+Enter submits.
- The information panel lists the last 3; a click opens the note to edit or delete it. **Worktree → Notes** is a
  panorama (the vendored ludicrama): the notes list is one section — **Add a note** leaves a new one on the
  worktree, and the table (where, the note, the model's reply, oldest first) is its content; a click on a row pans
  the strip horizontally to the opened note, whose section title is the note's type. ← (or a pan left) goes back.
  Every note shows its **id** (`#22 the worktree`, `#31 editor/server.py:12-14`) — the same id the MCP tools take
  (`get_note`, `delete_note`, `note_step`, …). The lists show summaries only (a preview, a runbook's `m/n done`);
  the full text is loaded when a note is opened, so a long list of runbooks never slows the page down.
- Every note has a type: `note` (the default) or `runbook`. A **runbook** is a Markdown entity: over MCP, `add_note`
  with `markdown` starting with a frontmatter block `---
type: ops.runbook
---` (title in frontmatter `title:` or the first `#` heading) — every fenced code block in the body is a step's
  command, the paragraph (or heading) right before the block what the command does. Equivalently, `title` + `steps`
  (each `{text: brief, command?}`) is serialized to the same Markdown. In the table a runbook is not expanded —
  the row shows the title, `m/n done`, and a `runbook` tag; a click opens it as **that Markdown page beside a
  terminal of its own for the note** — the terminal persists while the note exists (reopening the note, even in
  another window, attaches to the same shell; clearing the note ends it): each code block is a step, with
  a done checkbox and a **result** field in the block's header next to the **copy** button — clicking copy also
  ticks the step done — and the pasted output shows as a quote under the block. `note_step` sets a step's
  done/result by the note's id and the step's `n`; editing the note edits its Markdown; `add_note` with
  `replace: <id>` swaps a whole runbook in one call, and `clear_notes` clears it whole. The panel counts it as one
  note. A Markdown **file** with the same frontmatter opens as a tab in the same screen (runbook → file → info
  cycle); there the step state lives in memory only — the file is never written — while the tab's terminal is
  kept per file while the editor runs, even across tab closes and worktree switches (kill it on the Terminals
  page; the next open starts a fresh one).
- On a diff, the quote uses `-` for HEAD and `+` for the working copy; line numbers are the working copy's where
  present. The note is marked `on: diff`.
- Any number of notes per file. The server keeps the latest 200 in its database file (`lgp7-ide.db`, beside the
  settings, git-ignored): a restart keeps them.
- The MCP client is not notified; it reads notes when asked, and clears each one once handled.

## The agent CLI (Worktree → Agent CLI)

A chat page that runs the agent CLI on this system headlessly: each question is one `vibe -p … --output json`
(or `claude -p … --output-format json`) with the worktree as its working directory. Answers land above as Markdown (code blocks copyable),
the footer box asks; under each answer the run's tokens/cost and session. A fresh run's prompt carries the context
the editor knows (branch, changed files, open LLM notes, a pointer to the editor MCP) plus an optional `/skill`
prefix; a follow-up resumes the session id kept for the worktree (the classic `VIBE_CLI=python` CLI takes
`-p --resume`; the Rust TUI build does not) and only sends the question — the session already has the context.
The page's title names the worktree, and each worktree has its own agent
session — different worktrees run in parallel, one run per worktree at a time (`POST /api/agent/reset` forgets a
worktree's stored id; the page's header line shows the permission, model and MCP state in effect). What a run may do
without asking is the **headless agent permission** dropdown (Settings → behaviours; `agent_permission` in
`settings.user.toml`, applied at once, no restart): **edits** (the default) allows the read-only tools, file edits
and the editor's MCP, and denies the rest — claude runs with `--permission-mode acceptEdits --allowedTools
Read,Glob,Grep,LS,WebSearch,WebFetch,mcp__lgp7-ide__*`, vibe with `--agent accept-edits --enabled-tools
read,glob,grep,ls,edit,write,multi_edit,web_fetch,web_search,mcp__lgp7-ide__*` (so `ls` yes, arbitrary bash no);
**ask** sends every other tool call to the editor's MCP `approve` tool, shown as a yes/no modal on the page
(claude `--permission-prompt-tool mcp__lgp7-ide__approve`; a headless vibe run has no approval UI, so for vibe
`ask` resolves every prompt to deny — use **edits** or **all** with vibe); **all** auto-approves everything, bash included
(`vibe --auto-approve`, `claude --permission-mode bypassPermissions`) — headless has no approval dialog of its own,
and without auto-approving, every "ask" tool would be denied. Whether a run gets this editor's MCP server at all is
the **agent MCP** switch on the same behaviours tab (`agent_mcp`, default on): on, a claude run is given a per-run
`--mcp-config` file with only the lgp7-ide server — its token as `Bearer ${LGP7_MCP_TOKEN}`, never written to the
file — plus `--strict-mcp-config`; vibe has no per-run MCP flag, so it uses its own config either way (add the server
once with `python -m editor.mcp_token --config`). Either way, the MCP token reaches the agent only
through the `LGP7_MCP_TOKEN` environment variable, so it can call this editor's MCP tools back. The rest of the
settings live in `settings.user.toml` (MCP `set_setting` writes them, no restart):
`agent_cli` ("auto": first of vibe, claude on PATH, or a binary/path; extra choices via the `agent_cli_paths`
list), `agent_name` (the nickname the chat shows next to the agent's messages), `agent_model` (the model the CLI
runs; empty: the CLI's own default), `agent_enabled`, `agent_timeout_sec`,
`agent_max_turns` (vibe only), `agent_max_price` (vibe `--max-price`, claude `--max-budget-usd`). Per worktree, a
`[worktrees."<name>"]` table can set `harness_cwd` — the folder the harness starts in for that worktree (default: the
worktree itself), e.g. a parent directory when the editor is started from one holding several checkouts. Setting
`harness_cwd_global = true` on the default worktree's table makes its `harness_cwd` the start dir of every worktree's
harness runs — one place to start the harness from (MCP `set_setting` can set both). And
`default_worktree` (top level) picks the worktree the editor opens on when the browser has none pinned — a name or
an absolute path; the `default_worktree` shortcut (Ctrl+Shift+1) jumps to it.

## MCP

The editor is an MCP server: any MCP client (an LLM tool, a coding assistant, a chat app with MCP) can connect.
Why and how it fits beside an LLM harness, and setting it up: [MCP](mcp.md). `python -m editor.mcp_token --config`
prints a client configuration with the token filled in; `python -m editor.mcp_token --new` replaces the token.

| | |
|---|---|
| Endpoint | `http://127.0.0.1:8765/mcp` (the port from the settings) |
| Transport | Streamable HTTP, POST only: JSON answers, no event stream |
| Authentication | header `Authorization: Bearer <token>`; the token is in `.mcp-token` next to the editor, made on the first start, readable by its owner only |
| Refused | requests from a browser (an `Origin` or `Sec-Fetch-Site` header), and any other host |

A client needs three things: the URL, the HTTP transport, and the header. Clients with a command line take them
as arguments (see the client's own documentation); clients configured with JSON use the common `mcpServers` shape,
with the token's value in place of `<token>`:

```json
{
  "mcpServers": {
    "editor": {
      "type": "http",
      "url": "http://127.0.0.1:8765/mcp",
      "headers": { "Authorization": "Bearer <token>" }
    }
  }
}
```

Tools load when the client connects: after the editor gains a tool, reconnect the client.

- Read: worktrees, files, git status, diffs, the page's state (worktree, tabs, active tab, selection, unsaved
  content), plugin problems and plugin status, a worktree's metadata (`worktree_info`).
- Notes: `list_notes` reads the [LLM notes](#llm-notes) left for it, `clear_notes` clears them once handled.
- Act: open and close tabs, in the worktree on screen only. Closing a tab with unsaved changes still prompts.
- No writes: saving, creating files, staging and committing stay in the UI.

## Shortcuts

| Action | Default | Does |
|---|---|---|
| `mode` | Ctrl+Shift+M | switch regular mode (All files) and change mode (Changed only) |
| `close_tab` | Ctrl+Shift+X | close the active tab, as its × does (same prompts) |
| `cycle_tab` | Ctrl+Shift+Y | cycle the active tab's views, as a click on it does |
| `llm_note` | — | an LLM note on the selection or the file; with no tab open, on the worktree (unbound by default; the selection menu and the panel's Add a note leave one too) |
| `notes` | Ctrl+Shift+H | the Notes page: every LLM note on the worktree as a table |
| `ai` | Ctrl+Shift+K | the Agent CLI page: a client for the agent CLI on the system, run headlessly in this worktree (one run per question) |
| `stage_close` | Ctrl+Shift+A | change mode only: stage the active tab's file and close it, no prompt, then open the next file with unstaged changes (path order, wrapping; a diff, or the file when new) to review the changes one by one; unsaved edits are saved first (a refused save stops it). When nothing is left to review and only terminal tabs are open, they are detached (the shell keeps running, as Ctrl+`` does) and the action screen with the commit box shows |
| `actions` | Ctrl+Shift+E | show the action screen for the current worktree: close its tabs (a dirty one asks), so the empty side with the mode pivot, the actions and the commit box shows. Combine with a `[worktree_shortcuts]` combination for a given worktree's action screen |
| `term_wrap` | Ctrl+Shift+U | toggle word wrap in the active terminal tab |
| `editor_wrap` | Ctrl+Shift+L | toggle word wrap (line wrapping) in the text editors; kept in this browser (localStorage) |
| `term_show` | ``Ctrl+` `` | attach the worktree's terminal tab (the one running there, started if it is not) |
| `default_worktree` | Ctrl+Shift+1 | open the default worktree (the `default_worktree` setting; toasts when it is not set) |

A **file, diff or terminal tab can be pinned** (the pin button on its tab header, the flat pin icon): a pinned tab stays
open when you switch to another worktree — it keeps its own worktree and file. Unpin it to let the switch close it.
The × and the `actions` shortcut still close a pinned tab.

Worktree → **Settings** → **shortcuts** opens the section that edits them: one field per action, one row per worktree shortcut, an
add row at the end. Each change is written to `settings.user.toml` (tables `[shortcuts]` and `[worktree_shortcuts]`)
at once and the keys follow at once — no reload. A combination is modifiers (`Ctrl`, `Alt`, `Shift`, `Meta`) and one
key joined by `+` (`"Ctrl+Shift+K"`, `"F6"`); an empty field removes the shortcut, and an invalid one is refused
with why. Letters and digits match the physical key (`event.code`), so the defaults work on a Mac, and Caps Lock
makes no difference — but Shift is a modifier, so `Ctrl+Shift+I` and `Ctrl+Shift+i` are the same combination.
Choosing one Chrome keeps for itself (`Ctrl+T`, `Ctrl+Shift+I`, …) shows a warning under the field: the page may
never receive such a key. Shortcuts are ignored while a dialog is open.

Table `[worktree_shortcuts]` jumps straight to a worktree: `"Alt+P" = "git.frederico.me/editor"` makes Alt+P switch
the picker to that worktree (named as the picker lists it; a worktree not under the current root only gets a
notification). The combinations are spelled like the ones above. They live in `settings.user.toml` with the rest of
the local settings — per installation, so changing the scanned root keeps them.


A shortcut whose effect may not show on screen says what it did in a notification bar across the top, gone
after a few seconds: switching the files view (*all files*, *changed only*) is one, by Alt+M or by the Files menu;
Files → Notify on switch (or Settings → appearance → Files view notification) turns that one off. Plugins may use the same
bar (headed by the plugin's name). Worktree → Settings → appearance → Notifications hides them all.
## Display

- Worktree → **Settings** opens one page with pivot tabs on top — **appearance**, **behaviours**, **code editor**,
  **shortcuts**; each change applies at once. The page's look is the LGP7 design
  (vendored `static/vendor/lgp7`, always on: big thin lowercase headings, the action screen as a plain list).
- **Accent colour** (appearance tab): one of the Windows Phone 7 accents — blue (the default), brown, green, lime,
  magenta, orange, pink, purple, red, teal. It recolors links, switches, the current tab and marks at once.
- **Light or dark**: Follow the OS (the default), Light or Dark. It applies to the page, the editor themes (the
  light-mode or the dark-mode one) and the Markdown preview.
- **Preview side**: which side of a split view a preview is on — Right (the default) or Left. It applies to anything
  with a preview (today Markdown), at once, without a restart.
- **Window scale** (Linux app window): 1 is native; 1.25, 1.5, 1.75, 2, 2.5 or 3 pass `--force-device-scale-factor`
  to the Chromium window — for X11 displays without fractional scaling, where the UI renders small. macOS scales
  natively, so the flag is Linux-only. Applies the next time the app window opens.
- The **behaviours** tab lists the switches that change how the editor acts — file info on changed-file tabs, whether
  agent CLI runs get the editor's MCP server — and the **headless agent permission** dropdown (edits / ask / all,
  see *The agent CLI* below). Each change is kept in `settings.user.toml` and applies at once.
- The **code editor** tab lists the vendored CodeMirror addons (folding, search, bracket matching,
  completion…), each with an on/off switch. The switches are kept in this browser (localStorage), not on the server;
  flipping one applies to the open editors at once. Code folding is on by default (gutter markers, Ctrl-Q).
- It also sets the editor's colour theme for each OS mode (any theme in either: the two Ludicrous Good Phone 7
  ones are the defaults and match the page, plus Gray, Solarized light and dark, Hacker, Borland and more) and
  the code font and size (editor and diffs), and the left panel's font and size (worktree picker, file tree).
  Changes apply to open tabs at once and are saved in
  `settings.user.toml` (`[appearance]`). Only vendored fonts are offered — JetBrains Mono, IBM Plex Mono,
  Source Code Pro, Cascadia Code, Ubuntu Mono, VT323 (a terminal font) and Selawik (an open font with Segoe UI's
  metrics, the default panel font), all shipped in `static/vendor/fonts`.
  Mermaid diagrams take the mode when they render.
- The server names each file's language by file name, then extension, then the `#!` line; colours and language
  plugins follow it. PEM files (`.pem`, `.crt`, `.cer`, `.csr`, `.key`) are highlighted.
- Images, PDF, audio and video are rendered; other binary files show a notice.
