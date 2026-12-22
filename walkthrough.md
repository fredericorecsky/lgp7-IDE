# LGP7 IDE — walkthrough

A quick tour for end users: get it from GitHub, run it, point it at your own source
code, and see the basics — files, diffs, committing, LLM notes, and the light/dark mode.
MCP setup is intentionally skipped here; it is for LLM clients, see [docs/mcp.md](docs/mcp.md).

Requires Python 3.11+, [uv](https://docs.astral.sh/uv/), git and make (macOS or Linux).

## 1. Get it from GitHub

Clone the repository:

```
git clone https://github.com/fredericorecsky/lgp7-IDE.git editor
cd editor
```

or download a release archive and unpack it:

```
tar -xzf lgp7-ide-*.tar.gz     # the version is in the file name, e.g. lgp7-ide-0.9.0.tar.gz
cd lgp7-ide-*
```

## 2. Install and run

```
make check-requirements   # what this machine has / is missing; changes nothing
make venv                 # creates .venv and installs the one dependency, hash-checked
make run                  # starts the editor in the background, opens http://127.0.0.1:8765
```

With Chromium or Chrome installed it opens as its own window on a dedicated browser
profile; `NO_BROWSER=1 make run` just starts the server. `make stop` stops it,
`make status` says whether it runs, `make logs` follows the log.

## 3. Choose the base dir — your own source code

On the first run there is no `settings.user.toml` yet and the page asks for the folder
that holds your git checkouts — type a path or browse from your home folder — then keeps
the choice in `settings.user.toml`, next to the editor. Every checkout below that folder
becomes a worktree in the picker. Later, **Worktree → Change the root** asks again.

For this tour the root is the folder that contains the editor checkout itself — in these
screenshots, a folder holding only public repositories, so the picker lists just those:

![First run: choose the base folder](walkthrough/03-welcome.png)

## 4. The main screen

One worktree at a time: the picker on top left, its file tree below (git marks on the
files), tabs and views on the right; with no tab open, the action screen shows the
files-view pivot, the actions and the worktree's info panel.

![Main screen](walkthrough/01-main.png)

The file tree, expanded:

![File tree](walkthrough/04-tree.png)

The **Worktree** menu holds the settings pages and help:

![Worktree menu](walkthrough/02-worktree-menu.png)

## 5. Basic functions: files in tabs

Click a file in the tree to open it in a tab. Click the **active** tab to cycle its views
(file → preview → info; for a change, diff → edit → blame).

![A file open in a tab](walkthrough/05-file.png)

One more click on the active tab shows the file's **info**: what the file is, its git state,
and what the plugins say about it (problems included):

![File info: details and plugin sections](walkthrough/06-info.png)

Markdown shows beside its rendered preview:

![Markdown with preview](walkthrough/07-preview.png)

## 6. Change mode: all files vs changed only, and the diff

The **Files** menu (or the pivot on the action screen) switches between *all files* and
*changed only* — the tree then lists just what git sees changed, with its marks.

![Changed only](walkthrough/08-changed.png)

Opening a changed file starts on its side-by-side diff against HEAD:

![Diff tab](walkthrough/09-diff.png)

## 7. The commit screen

In *changed only* the tree lists just the changed files:

![Changed only in a demo worktree](walkthrough/10-demo-changed.png)

**Stage all** stages everything; once all is staged, the commit box appears on the action
screen — write the message, **Commit** (or Cmd/Ctrl+Enter). Per-file Stage / Commit… /
Stash / Revert… are in the file's tab menu.

![Commit box](walkthrough/11-commit-box.png)

## 8. LLM notes

Select text in a file, right-click → **LLM note**, write the remark, **Leave note**. Notes
are listed on the worktree's info panel and under **Worktree → Notes**. An MCP client reads
them with its `list_notes` tool — connecting MCP is covered in [docs/mcp.md](docs/mcp.md),
using the notes is just calling that tool.

![Selection menu](walkthrough/12-selection-menu.png)

![Leave a note](walkthrough/13-note-modal.png)

![Notes page](walkthrough/14-notes.png)

## 9. Appearance: skin, themes, light/dark mode

**Worktree → Appearance** sets the page skin, the editor colour theme for light and dark
mode, fonts and the preview side. *Light or dark* follows the OS by default; set it
explicitly to force a mode:

![Appearance](walkthrough/15-appearance.png)

![Light mode](walkthrough/16-light.png)

## 10. This document in the preview

The preview serves local images from the app itself, so this file renders with its screenshots (and opening one in a new tab shows the image):

![walkthrough.md in the preview](walkthrough/17-walkthrough-preview.png)

## 11. More

- **Terminal**: the *Terminal* action opens a terminal tab (xterm.js) in the worktree.
- **Help**: Worktree → Help, or [docs/help.md](docs/help.md), covers every behaviour.
- **Shortcuts**: Worktree → Shortcuts; editable in `settings.user.toml`.
- Tests: `make test`. Full docs: [README.md](README.md), [QUICKSTART.md](QUICKSTART.md), [GUIDELINES.md](GUIDELINES.md), [docs/](docs/).
