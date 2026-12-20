# LGP7 IDE — help

LGP7 IDE is an opinionated IDE built around one workflow: pick a worktree, read and change its files, review what
git sees changed, stage it one file at a time, commit. It is made for a calm pace and takes turns with other tools:
write and version here, run and debug in a terminal or the tool you prefer, then come back to read the result. It
does not run code, on purpose.

It is also made to sit beside an LLM harness, over MCP: a passive companion that keeps what is on screen and the
notes left for the model, and answers when asked ([MCP](mcp.md)).

More: [Quickstart](../QUICKSTART.md) (install and run) · [Plugins](plugins.md) (what they do, writing one) ·
[MCP](mcp.md) (the model's side) ·
[Design](../DESIGN.md) (the interface and its look) · [Guidelines](../GUIDELINES.md) (the code's rules).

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
it; a toggle flips in place. The selection menu (a right-click) stays small, beside the pointer.

| Title | Items |
|---|---|
| Worktree | Change the root; Rescan the root for checkouts; Plugins; Appearance; Help |
| Files | All files; Changed only; Refresh; Notify on switch (a toggle). Under its name: the shortcut that switches the view |

Server settings (root, scan depth, port, plain folders, plugins) live in `settings.toml`, overridden by
`settings.user.toml`, and take effect on restart.

## File tree

The picker lists every git checkout under the root, down to the configured depth and skipping excluded folders,
and the plain folders listed in the settings. A new checkout appears after Worktree → Rescan.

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
- New file tabs and Help are not restored.
- The close button (×) sits at the left of each tab.
- A click on an inactive tab activates it. A click on the active tab cycles its views:

  | Tab | Cycle |
  |---|---|
  | file, image, PDF | the file → `info` |
  | Markdown | split → `preview` → `file` → `info` |
  | diff | `diff` → `edit` → `blame` |
  | help, plugins, appearance | none (Help: a row of the documents on top moves between them) |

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
  Appearance → Preview side → Left. A click on the active tab cycles split → preview → file; the tab label
  shows `preview` or `file`.
- The preview renders the saved file, not unsaved edits. It refreshes on save and on reload.
- Front matter is shown as a key/value table.
- Links to files in the worktree open as tabs; `#anchors` scroll; links outside the worktree are rendered as
  plain text. Images are not displayed.
- Mermaid code blocks render as diagrams; a broken block shows its error without affecting the others. A page to
  try them: `tests/fixtures/preview-check.md`.

## Action screen

With no tab open, the right column lists the actions available for the worktree. Above them, a quiet indicator
names the files view: *all files* or *changed only*, the current one brighter.

| Action | Shown | Does |
|---|---|---|
| New file | always | an empty tab; on close, a folder picker (starting at the last opened folder) asks for the path; existing paths are refused |
| New folder | always | a folder picker and a name (`a/b` creates both); existing paths are refused |
| Delete… | All files view | pick a file (click it) or a folder (open it); a folder needs **Recursive** on; a link is deleted, never what it points to; the worktree itself cannot be picked |
| Stage tracked changes | tracked files have unstaged changes | `git add -u`: edits and removals; untracked files stay out |
| Stage all (with new files) | anything is unstaged or untracked | `git add --all`: edits, removals and new files; ignored files stay out |
| Commit box | there are changes and all are staged | Cmd/Ctrl+Enter commits; git hooks run; the tree then returns to All files |

Beside the actions, the information panel changes with the mode:

| Mode | Shows |
|---|---|
| Regular (All files) | the branch, the pull request in one line, the last 3 LLM notes (a click edits or deletes one; with none, **Add a note** leaves one on the worktree) |
| Change (Changed only) | the branch, the remote branch with commits ahead and behind (as last fetched; nothing is fetched), the pull request (link, state, review, checks), counts of changed, staged and untracked files, the last 3 commits |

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
  (PostgreSQL 18 syntax while typing and on save; statements; needs `make plugins-venv`), `ruff` (with the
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
  the plugins page as a tab. On the left, every plugin that comes with the editor, each with a toggle (on, off)
  and, when on, `[ok]` or `[fail]` with why it fails. A toggle loads or drops the plugin at once and stores the
  list as `[plugins] enabled` in `settings.user.toml`. On the right, the plugins' log since the editor started
  (loads, checks, status changes, failures, their own messages); a click on a plugin's name shows instead what it
  does (its description) and its own log lines, and **All plugins' log** goes back.
  The page asks again each time it shows. A plugin that is not working never blocks a save.

## LLM notes

An LLM note attaches a remark to lines of a file, a file, or the worktree, for whatever LLM is connected over
[MCP](#mcp).

- Left from the [selection menu](#selection-menu) (on the selected lines of a file or a diff, or on text selected
  in a file's `info` view, quoted and marked `on: info`), or from the information panel (on the worktree). Cmd/Ctrl+Enter submits.
- The information panel lists the last 3; a click opens the note to edit or delete it.
- On a diff, the quote uses `-` for HEAD and `+` for the working copy; line numbers are the working copy's where
  present. The note is marked `on: diff`.
- Any number of notes per file. The server keeps the latest 200, in memory only: a restart discards them.
- The MCP client is not notified; it reads notes when asked, and clears each one once handled.

## MCP

The editor is an MCP server: any MCP client (an LLM tool, a coding assistant, a chat app with MCP) can connect.
Why and how it fits beside an LLM harness, and setting it up: [MCP](mcp.md). `make mcp-config` prints a client
configuration with the token filled in; `make mcp-token-new` replaces the token.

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
| `mode` | Alt+M | switch regular mode (All files) and change mode (Changed only) |
| `close_tab` | Alt+W | close the active tab, as its × does (same prompts) |
| `cycle_tab` | Alt+T | cycle the active tab's views, as a click on it does |
| `llm_note` | Alt+N | an LLM note on the selection or the file; with no tab open, on the worktree |
| `stage_close` | Alt+A | change mode only: stage the active tab's file and close it, no prompt, then open the next file with unstaged changes (path order, wrapping; a diff, or the file when new) to review the changes one by one; unsaved edits are saved first (a refused save stops it) |

Set them in `settings.user.toml`, table `[shortcuts]`: modifiers (`Ctrl`, `Alt`, `Shift`, `Meta`) and one key
joined by `+` (`"Ctrl+Shift+K"`, `"F6"`); `""` removes one. Letters and digits match the physical key, so Alt+M
works on a Mac. Read when the page loads: reload after a change. Shortcuts are ignored while a dialog is open.


A shortcut whose effect may not show on screen says what it did in a notification bar across the top, gone
after a few seconds: switching the files view (*all files*, *changed only*) is one, by Alt+M or by the Files menu;
Files → Notify on switch (or Appearance → Files view notification) turns that one off. Plugins may use the same
bar (headed by the plugin's name). Worktree → Appearance → Notifications hides them all.
## Display

- Worktree → Appearance opens a page in a tab; each change applies at once. It sets the **skin** of the page: Ludicrous Good Phone 7 (the default: big thin lowercase
  headings, the action screen as a plain list, bordered buttons only in dialogs) or None (the plain page).
- **Light or dark**: Follow the OS (the default), Light or Dark. It applies to the page, the editor themes (the
  light-mode or the dark-mode one) and the Markdown preview.
- **Preview side**: which side of a split view a preview is on — Right (the default) or Left. It applies to anything
  with a preview (today Markdown), at once, without a restart.
- It also sets the editor's colour theme for each OS mode (any theme in either: Ludicrous Good Phone 7 and its
  light version are the defaults and match the skin, plus Gray, Solarized light and dark, Hacker, Borland and more) and
  the code font and size (editor and diffs), and the left panel's font and size (worktree picker, file tree).
  Changes apply to open tabs at once and are saved in
  `settings.user.toml` (`[appearance]`). JetBrains Mono, IBM Plex Mono, Source Code Pro, Cascadia Code, Ubuntu
  Mono, VT323 (a terminal font) and Selawik (an open font with Segoe UI's metrics, the default panel font)
  come with the editor; SF Mono, Fira Code, Menlo, Monaco and Courier New are
  used when installed, else the system monospace.
  Mermaid diagrams take the mode when they render.
- The server names each file's language by file name, then extension, then the `#!` line; colours and language
  plugins follow it. PEM files (`.pem`, `.crt`, `.cer`, `.csr`, `.key`) are highlighted.
- Images, PDF, audio and video are rendered; other binary files show a notice.
