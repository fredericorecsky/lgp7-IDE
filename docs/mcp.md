# MCP

LGP7 IDE is meant to work beside an LLM harness: a coding agent, an assistant in a terminal, a chat app, anything
that speaks the [Model Context Protocol](https://modelcontextprotocol.io). The IDE is the human's side of the work;
the harness is the model's. MCP is the line between them.

## A passive companion

The IDE never calls the model and never acts on its own. It keeps context, and answers when asked:

- **What is on screen.** The worktree, the open tabs, the active file, the selected lines and their text, and what
  is typed but not saved.
- **Notes.** The user selects lines (in a file, a diff or a file's Info view) and leaves a remark on them, or on a
  whole worktree: *this function is wrong*, *look at this first*, *why does this fail?* Each note keeps the quoted
  lines, the file and the line numbers.
- **What the plugins found.** Syntax errors and lint, also in unsaved text, and which plugins work.
- **What git knows.** Branch, upstream, recent commits, changed files, diffs.

Nothing reaches the model until the harness asks. The user leaves notes as breadcrumbs while reading code, then
tells the model to read them; the model lists the notes, reads what they point at, does the work, and clears each
note once handled. The user reviews the result in the IDE, leaves new notes, and asks again.

## Why it helps

- **Fewer tokens.** Instead of pasting code and explaining where it is, the user points at it. The model gets the
  exact lines and their place, and reads more only if it needs to.
- **Better context.** A note is tied to lines, a file and a worktree, and the model also sees what the user has open
  and selected. "This" in a request has a precise meaning.
- **A place to put context.** Notes wait in the IDE until the model reads and clears them, so remarks can be
  collected over a reading session and handed over at once. They are kept in the IDE's own database file (the latest
  200): a restart of the IDE keeps them.

## What the model can and cannot do

| Can | Cannot |
|---|---|
| read worktrees, folders, files (with line numbers), git status, diffs | save, create or delete a file |
| read the page's state: tabs, selection, unsaved text | stage, commit, stash or revert |
| read and clear notes | — |
| leave a note for the user (`add_note`; hard limits: 50 on one file, 100 without a file per worktree, 50 command blocks per runbook) — plain: just `text`; runbook: a Markdown entity, `markdown` starting with a frontmatter block `---
type: ops.runbook
---` (title in frontmatter `title:` or the first `#` heading) — every fenced code block in the body is one step's command, the paragraph (or heading) right before the block what the command does; equivalently `title` + `steps`, each step `{"text": brief, "command": shell command?}`, serialized to the same Markdown. The user runs it as that Markdown page beside a terminal of its own (the command a copyable code block that also ticks the step, a done checkbox and a result field per step); a corrected runbook swaps whole via `replace: <note id>`; every note has a `type`: `note` (the queue), `runbook`, or `context` — a plain-text note with `state` (open/done) and an `updated` timestamp: the worktree's state, not a to-do. It is out of the queue (`list_notes` skips it unless `types: ["context"]` is passed), never pruned by the 200-note cap, goes away only with the worktree, closes with `set_note_state` (done) and is rewritten in place via `replace` | edit or delete a note the user left |
| set a runbook step's done flag and/or pasted output (`note_step`, by the note's id and the step's 1-based `n` among the Markdown's code blocks) | — |
| close or reopen a context note (`set_note_state`, state open/done — closing it without deleting it) | — |
| reply to a note (`reply_note`, call again to replace it — shown read-only, the user cannot edit it; max 500 characters, but 200 plain text on a note on code lines, whose reply shows inside the code widget) | change a note's text |
| read plugin problems and plugin status | change settings or enable plugins |
| open or close a tab in the worktree on screen (a tab with unsaved changes still asks the user) | open tabs in another worktree, or switch the one on screen |
| tell the IDE to re-read the tree, git status and open tabs (`refresh`) after files changed behind its back — a plugin wrote them, or git ran elsewhere | change files itself |

Every path goes through the same checks as the page: confined to the worktree, `.git` never read. The model works
on files through its harness's own tools; the IDE is where the human reads, reviews, stages and commits.

## Tools

| Tool | Answers |
|---|---|
| `editor_view` | the worktree, tabs, active tab, selection (path, lines, text) and which tabs are unsaved |
| `unsaved_changes` | what is typed but not saved, as a diff against the file on disk |
| `list_notes` | the notes left for the model, oldest first, as **summaries** (id — the same the editor UI shows — type, where, title/preview, `state`, `updated`; a runbook's steps as `n`/`done` only — no full text, no step results). By default only the queue (plain `note`s); pass `types` to also list `runbook` and/or `context`, and `full: true` for full notes. `get_note(id)` returns one note in full (text; a runbook's parsed `steps` with `command`/`result`) — iterate notes one at a time instead of listing full text |
| `get_note`, `delete_note`, `note_history`, `clear_notes` | `get_note(id)`: one note in full. `delete_note(id)`: remove any note by id (a runbook clears whole, its terminal with it; works even when the note's worktree is gone from the root). `note_history(id)`: the few previous versions kept before each edit/replace. `clear_notes`: takes handled queue notes only (all when no ids) and refuses runbook/context ids |
| `note_step` | set one runbook step's `done` and/or pasted `result` |
| `set_note_state` | close or reopen a context note (state done/open) |
| `plugin_problems` | the plugins' problems (line, column, message, severity, plugin), from the last save or the unsaved text |
| `plugin_status` | each enabled plugin: ok, unavailable or failing, and why |
| `worktree_info` | kind (main, linked or plain folder) and the main worktree for a linked one, branch, upstream (ahead and behind as last fetched), last commits, pull request, the commit identity (user) |
| `list_worktrees`, `list_folder` | the worktrees the IDE knows; one folder's entries |
| `git_status`, `file_diff` | a worktree's changed files; one file against HEAD |
| `read_file` | a text file as saved, with line numbers, whole or a range |
| `open_tab`, `close_tab` | a file or its diff opened or closed in the user's IDE |
| `refresh` | files changed behind the editor's back (plugin writes, git elsewhere): the tree, git status and open tabs re-read; the worktree on screen when left out |
| `get_settings`, `set_setting` | the editor's local settings that matter for sessions — `default_worktree`, `agent_cli`, `agent_name` (the agent's chat nickname), `agent_cli_paths`, per-worktree `[worktrees."<name>"]` `harness_cwd` and `harness_cwd_global` (on the default worktree: true makes its `harness_cwd` the start dir of every worktree's harness runs) — read live; `set_setting` writes `settings.user.toml` (comments kept) and applies at once, no restart |

The server also sends the client short instructions on these tools when it connects.

## Setting it up

1. **Start the IDE** (`make run`). The first start makes the token: 32 random bytes in `.mcp-token`, next to the
   IDE, readable by its owner only and never in git.
2. **Get a ready configuration**, with the URL (the port from the settings) and the token filled in:

   ```
   python -m editor.mcp_token --config
   ```

   It prints the common `mcpServers` JSON:

   ```json
   {
     "mcpServers": {
       "lgp7-ide": {
         "type": "http",
         "url": "http://127.0.0.1:8765/mcp",
         "headers": { "Authorization": "Bearer <token>" }
       }
     }
   }
   ```

   Put it where the client keeps its MCP servers. A client set up from its own command line takes the same three
   things as arguments: the URL, the HTTP transport, and the header; see its documentation.
3. **Reconnect the client.** Its tools load when it connects, so reconnect after an IDE update too.
4. **Check it**: ask the model what is open in the IDE. It calls `editor_view` and answers with the worktree and
   the tabs; with no IDE page open in a browser, it says so.

## The token

| Command | Does |
|---|---|
| `make mcp-token` | prints the token (makes one when missing) |
| `python -m editor.mcp_token --config` | prints a client configuration with the token in it |
| `python -m editor.mcp_token --new` | replaces the token with a new one |

The token outlives restarts, so a client is set up once. Replace it when it may have been seen by anyone else:
`python -m editor.mcp_token --new`, then restart the IDE (`./lgp7 restart`) and give the new token to every client
(run `python -m editor.mcp_token --config` again). Until the restart, the running IDE still takes the old one.

## What the server accepts

| | |
|---|---|
| Endpoint | `http://127.0.0.1:8765/mcp` (the port from the settings) |
| Transport | Streamable HTTP, POST only: JSON answers, no event stream |
| Authentication | the header `Authorization: Bearer <token>`; anything else is refused |
| Refused | requests from a browser (an `Origin` or `Sec-Fetch-Site` header) and any host but 127.0.0.1 |

## A session, step by step

1. The user opens a worktree and reads. On a confusing function they select its lines, right-click, **LLM note**:
   *this returns early on an empty list: intended?* On a failing test: *start here*.
2. In the harness: *read my notes in the IDE and handle them*.
3. The model calls `list_notes`, then `read_file` or `file_diff` around each quote, maybe `editor_view` and
   `plugin_problems`, makes its changes with its own tools, and calls `clear_notes` for the handled notes in the
   same turn. This protocol is also stated by the server itself: in the `instructions` sent on `initialize` and in
   the `list_notes`/`clear_notes` tool descriptions — a note that was read must never be left uncleared. At session
   start it also lists `types: ["context"]` to read the worktree's state notes; those are never cleared — it closes
   one with `set_note_state` and rewrites it via `replace`.
4. The changed files show in the IDE's *Changed only* view. The user reviews each diff, stages it with **Alt+A**,
   leaves a note where something is still off, and asks again.
