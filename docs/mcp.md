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
| leave a note for the user (`add_note`; hard limits: 50 on one file, 100 without a file per worktree) | edit or delete a note the user left |
| reply to a note (`reply_note`, call again to replace it — shown read-only, the user cannot edit it; max 500 characters, but 200 plain text on a note on code lines, whose reply shows inside the code widget) | change a note's text |
| read plugin problems and plugin status | change settings or enable plugins |
| open or close a tab in the worktree on screen (a tab with unsaved changes still asks the user) | open tabs in another worktree, or switch the one on screen |

Every path goes through the same checks as the page: confined to the worktree, `.git` never read. The model works
on files through its harness's own tools; the IDE is where the human reads, reviews, stages and commits.

## Tools

| Tool | Answers |
|---|---|
| `editor_view` | the worktree, tabs, active tab, selection (path, lines, text) and which tabs are unsaved |
| `unsaved_changes` | what is typed but not saved, as a diff against the file on disk |
| `list_notes`, `clear_notes` | the notes left for the model, oldest first; clearing them once handled |
| `plugin_problems` | the plugins' problems (line, column, message, severity, plugin), from the last save or the unsaved text |
| `plugin_status` | each enabled plugin: ok, unavailable or failing, and why |
| `worktree_info` | kind (main, linked or plain folder) and the main worktree for a linked one, branch, upstream (ahead and behind as last fetched), last commits, pull request, the commit identity (user) |
| `list_worktrees`, `list_folder` | the worktrees the IDE knows; one folder's entries |
| `git_status`, `file_diff` | a worktree's changed files; one file against HEAD |
| `read_file` | a text file as saved, with line numbers, whole or a range |
| `open_tab`, `close_tab` | a file or its diff opened or closed in the user's IDE |

The server also sends the client short instructions on these tools when it connects.

## Setting it up

1. **Start the IDE** (`make run`). The first start makes the token: 32 random bytes in `.mcp-token`, next to the
   IDE, readable by its owner only and never in git.
2. **Get a ready configuration**, with the URL (the port from the settings) and the token filled in:

   ```
   make mcp-config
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
| `make mcp-config` | prints a client configuration with the token in it |
| `make mcp-token-new` | replaces the token with a new one |

The token outlives restarts, so a client is set up once. Replace it when it may have been seen by anyone else:
`make mcp-token-new`, then restart the IDE (`make stop && make run`) and give the new token to every client (run
`make mcp-config` again). Until the restart, the running IDE still takes the old one.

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
   the `list_notes`/`clear_notes` tool descriptions — a note that was read must never be left uncleared.
4. The changed files show in the IDE's *Changed only* view. The user reviews each diff, stages it with **Alt+A**,
   leaves a note where something is still off, and asks again.
