# LGP7 IDE — design

How the interface is laid out, how the work flows through it, and the visual language of its default skin. For what
each control does in detail, see the help ([docs/help.md](docs/help.md)); for the code's layers,
[GUIDELINES.md](GUIDELINES.md).

## What the interface is for

One person, on their own machine, moving between several git checkouts. Most of the time is spent reading and
reviewing (files, diffs, blame, what a file is), less writing. The interface is built around that: it shows one
worktree at a time, makes the changed files the centre of a review, and keeps every action that writes something
behind a deliberate step.

## The pace it is built for

Calm, unhurried work: read, think, change a little, look again. The IDE takes turns with the other tools instead of
trying to be all of them:

- **Here:** read, tune, adjust, write, save, review the diff, stage, commit.
- **Elsewhere:** run, test and debug, in a terminal or whatever tool fits the job. The IDE has no run button, no
  debugger, no terminal and no build integration, on purpose: running code is a different kind of attention, and
  mixing the two makes both noisier.
- **With or without an LLM:** the same turns. Over MCP the model reads what is open and the notes left for it,
  works with its own tools, and the result comes back here to be read and reviewed.

Plugins extend the reading side: they describe files, check them, show what an outside tool knows (a pull request,
a Docker build, a Terraform lock). They are viewers and follow-ups to the other steps, not a way to bring running,
writing or committing back in. The visual language below serves the same pace: few colours, no motion that is not
needed, nothing that asks for attention unless something needs an answer.

## Principles

- **Content over chrome.** No toolbar, no status bar, no icons. Section titles are the menus, and a menu opens as
  a page over the right column, its name as the heading and its items in large type; the open file takes the
  space.
- **One gesture to see more.** A click on the active tab cycles its views (file, info; diff, edit, blame; split,
  preview, file). No view switcher.
- **Nothing written behind the user's back.** There is no autosave and no save button: a file is saved when its tab
  is closed and the user says so. Plugins and actions change the text in the editor, never the file. A file
  changed on disk never silently replaces unsaved work.
- **Questions only at decisions.** Dialogs appear when something irreversible or ambiguous is about to happen
  (close with changes, revert, delete, a disk conflict), and offer every reasonable answer, not just yes or no.
- **State is visible without words.** A tab's frame says whether it is unsaved, waiting for checks or broken; the
  tree's letters say what git sees; a dot on the Worktree title says a plugin is not working.
- **A shortcut says what it did.** When a key changes something that may not be in view (the files view), a
  notification bar slides in across the top and leaves after a few seconds. Plugins use the same bar for what
  the user should see now. It takes the page's colours inverted (light on a dark page, dark on a light one), so it
  stands out without a new colour. Nothing else interrupts, and it can be turned off (*Appearance →
  Notifications*).
- **The OS decides light or dark, unless the user does.** Every skin and the default editor themes follow the
  OS; *Appearance → Light or dark* can fix it to one.

## Layout

```
+---------------------+------------------------------------------------+
| worktree  >         |  x edit app.py >   x diff util.py >            |  tabs
| [ picker         v] |------------------------------------------------|
|---------------------|                                                |
| files · changed (3) |   the active tab's view                        |
|   app.py         M  |   (editor, diff, blame, preview, info)         |
|   util.py        A  |                                                |
|                     |   with no tab open: the action screen          |
+---------------------+------------------------------------------------+
```

- **Left column:** the worktree picker and the file tree. Its two titles, *worktree* and *files*, open their menus.
- **Right column:** the tabs and the active view. With no tab open it becomes the **action screen**: a quiet
  indicator of the files view (*all files* or *changed only*, the current one brighter), the actions available
  for the worktree (new file, new folder, delete, stage, the commit box) beside an information panel
  (branch, remote, pull request, recent commits, notes).

## Screens, and their names

One window, two columns; everything else stacks on the right column. These are the names the markup, the CSS and
the documents use, so a note or a report can point at them.

| Name | Class / id | What it is |
|---|---|---|
| side panel | `.side` | the left column |
| worktree picker | `#worktree` | the drop-down naming the current worktree |
| file tree | `#tree` | the worktree's files, *all files* or *changed only* |
| main | `.main` | the right column: tab bar and views |
| tab bar, tab | `#tabs`, `.tab` | open files, diffs, new files, terminals; a click on the active tab cycles its views (file → info; svg: preview → info → file; tabled binary: info → data; diff → edit → blame; Markdown: split → preview → file → info; terminal → info) |
| view | `.view` | what a tab shows: editor, diff, blame, preview, info, a rendered file, a data table (`.data-table`), or a terminal (`.term-host` with xterm.js) |
| action screen | `#empty` | the right column with no tab open: the files-view pivot, the actions (file operations first, Terminal last), the commit box, the worktree info panel |
| menu page | `.menu-page` | a section title's menu, as a page over the right column |
| app page | `.app-page` | Plugins, Appearance, Code editor, Shortcuts, Notes, Help — a page over the action screen, above the menu that opened it |
| dialog | `.modal` | a question that needs an answer before anything happens |
| selection menu | `.menu` | the right-click menu, small, beside the pointer |
| toast | `.toast` | the notification bar across the top |

The stack, bottom first: **action screen ← menu page ← app page**. An app page opened from a menu keeps the menu
underneath: its back button (←), a click outside, or Escape closes the page back to the menu. The menu page itself
has a back button (←) and closes on Escape — a click outside it leaves it open (opening a file from the tree still
closes it). The action screen's own
pieces: the **files-view pivot** (`#mode-pivot`), the **actions** list (`.actions`), the **commit box**
(`#commit-box`), and the **worktree info** panel (`#worktree-info`).

An app page's inside, by page: **Help** is a pivot (`.pivot` of the documents' names) over the document itself
(`.doc`); **Plugins** is a pivot (`.pivot`: plugins, log) over the plugin list (`.plugins-list`, the picked plugin's
description and own log under it in `.plugins-detail`) or the whole log (`pre.plugins-log`); **Appearance** and
**Code editor** are rows (`.appearance-row`, the addon rows adding `.addon-row`); **Shortcuts** is rows too
(`.appearance-row` with a text field `.shortcut-field`; a worktree shortcut a `.shortcut-pair` of two fields and a
remove button, plus an add row); **Notes** is the notes list
(`.notes-list` of `.note-item`, each with its place (`.note-place`) and text (`.note-text`)) under an add button.

Controls keep a small vocabulary too: a **button** is outlined inside dialogs and plain text outside them in the
LGP7 skin (the action list, the commit command, menu titles); a **switch** is a menu toggle; a **drop-down** is a
`select` (the worktree picker, the Appearance rows); a **field** is an input or textarea; a **list** is a menu's
items or the action list.

## Flows

**First run.** Without a user settings file, the page opens a welcome dialog that asks for the folder holding the
git checkouts (a folder browser or a typed path). The choice is written to the settings; nothing is searched before
it. *Worktree → Change the root* asks the same question later, in the same dialog.

**Browse.** *Files → All files* lists the worktree. A click opens a file; a click on its active tab shows *info*:
what the file is, what git knows of it, and what the plugins found.

**Review.** *Files → Changed only* lists what git sees changed. A click opens the diff, HEAD on the left and the
working copy on the right; clicking the active tab moves to the editor and to blame. **Alt+A** stages the file,
closes it and opens the next file still to review, so a review is a loop: read, Alt+A, read. Closing a diff by its
button asks what to do with the file: close, stage, commit it alone, stash or revert.

**Commit.** Once everything is staged, the action screen shows the commit box; Cmd/Ctrl+Enter commits.

**Edit and check.** While typing, the tab's frame is blue; after a pause the plugins check the unsaved text and
their problems appear as underlines. An error turns the frame red, and a save with an error is refused, with the
cursor placed on the first problem.

**Check the plugins.** *Worktree → Plugins* opens the plugins app page over the action screen — not a dialog, not
a tab: the title **Plugins**, then a pivot with **plugins** and **log**, as in Help. The plugins tab is shaped like a
menu page (as *Worktree's* own menu): the plugins as a compact list on the left — small toggle, name, and `[ok]` or
`[fail]` in words when on — and on the right what the hovered or focused entry does; a click pins one, and its own
log lines appear under its description. The log tab shows the whole log.

**Run a shell.** The action screen's **Terminal** attaches the worktree's terminal tab (xterm.js over a stdlib PTY):
one per worktree — opening it anywhere attaches to the running one, started if it is not. Closing the tab only
detaches; the shell survives tab closes, worktree switches and reloads. ``Ctrl+` `` attaches it from anywhere. A
click on the active terminal tab cycles to its `info` view (id, pid, folder, size, environment, machine).

**Change the look.** *Worktree → Appearance* is an app page too: one row per choice, applied at once.

**Read the documents.** *Worktree → Help* shows the help and the other documents (quickstart, plugins, design,
guidelines) in the interface's own type and colours, not as a rendered file: a pivot row of their names on top,
links between them opening in place.

**Menus explain themselves.** On a menu page, the item under the pointer or the focus is described beside the
list, so a menu needs no separate documentation to be understood.

Dialogs are kept for questions that need an answer before anything happens; pages are for things to look at or
set.

**Leave a note for an LLM.** Select text, right-click, *LLM note*. An LLM tool connected over MCP reads the notes
and what is open, and clears each note once handled. It cannot write.

## The LGP7 skin

LGP7 stands for "Ludicrous Good Phone 7". The default skin is inspired by the Metro design language that Microsoft
introduced with Windows Phone 7 in 2010: typography as the interface, flat surfaces, content before decoration,
and motion and colour used sparingly. LGP7 IDE borrows those ideas only. It uses no Microsoft code, images or
icons, and it is not affiliated with or endorsed by Microsoft. Windows Phone is a trademark of Microsoft
Corporation.

### Rules

- **Type carries the hierarchy.** Section titles, tab names and the action list are large, thin and lowercase;
  details are small. There are no rules or boxes to separate things where size and space can do it.
- **Buttons live in dialogs.** Outside a dialog, an action is a line of text: the action list, the commit
  command, the menu titles. Inside a dialog, every button has the same outline; the accent fills the one under
  the pointer, red a destructive one.
- **One accent, used for attention.** Cyan marks what the pointer is on, the focus, the cursor and the
  information panel's headings. Nothing rests in the accent colour.
- **Square corners, no shadows, no gradients.**
- **Form controls match the page.** Drop-downs and fields use the page's colours and font, outlined like a dialog
  button.

### Typography

| Use | Font | Size | Weight |
|---|---|---|---|
| Section titles (*worktree*, *files*) | Selawik | 24 px | 200, lowercase |
| Action list | Selawik | 26 px | 200, lowercase |
| Tab names | Selawik | 18 px | 200, lowercase |
| Dialog titles | Selawik | 32 px | 200, lowercase |
| File tree, panels, body | Selawik | 13–15 px | 300 |
| Code, diffs, blame, logs | the chosen code font (monospace) | 13 px by default | 400 |

Selawik is an open-source font published by Microsoft under the SIL Open Font License 1.1, metrically compatible
with Segoe UI. It ships with the editor, unmodified (licence in `static/vendor/fonts`). Where it is missing, the
stack falls back to the system's interface font.

### Colour

| Token | Dark | Light | Used for |
|---|---|---|---|
| background | `#000000` | `#ffffff` | the page, the editor |
| text | `#ffffff` | `#000000` | everything readable |
| dimmed | `#555555` | `#aaaaaa` | inactive tabs, line numbers |
| muted | `#a0a0a0` | `#6b6b6b` | secondary text, labels |
| surface | `#1f1f1f` | `#f2f2f2` | dialogs, menus |
| accent | `#1ba1e2` | `#1ba1e2` | pointer, focus, cursor, panel headings |
| danger | `#e51400` | `#e51400` | destructive buttons, errors |
| added / removed / changed lines | `#12361f` / `#4a1414` / `#3a3210` | `#d9f2de` / `#f9dcdc` / `#f7efcd` | diffs, problem lines |

Diff tints are dark in dark mode and pale in light mode, so the text on them always keeps its contrast.

### Editor themes

Two CodeMirror themes match the skin: *Ludicrous Good Phone 7* (black) and *Ludicrous Good Phone 7, light*
(white). They are the defaults for the OS's dark and light modes. Syntax colours are few: keywords in the accent,
strings green, numbers orange, definitions magenta, comments grey; the light theme uses darker shades of the same
colours. Any other theme can be chosen per mode in *Worktree → Appearance*.

## The plain skin

*Worktree → Appearance → Skin → None* turns the skin off: a conventional interface with small uppercase section
labels, bordered rounded buttons and the system's colours, still following the OS's light or dark mode. Everything
works the same in both skins. The skin changes how things look, never what they do.

## Accessibility

- Every control is reachable by keyboard and shows a visible focus outline in the accent colour.
- Colour is never the only signal: git states are letters (`M`, `A`, `U`), problems are underlined, and a dialog
  names its choices.
- Light and dark follow the OS, or the user's choice; text keeps its contrast on every tinted background.
- Shortcuts can be changed or removed in the settings.

## Changing the design

- The skin is CSS only, in `static/skins.css`, scoped to `html[data-skin="…"]`. It changes how things look, never
  the markup or the behaviour.
- Colours and fonts are tokens (custom properties) defined once per mode; rules read the tokens, not literal
  colours. The mode is `<html data-mode>`, set by the page from the setting or the OS; the CSS never asks the OS
  itself.
- A new skin or editor theme is added to the choices in `editor/appearance.py`, documented in the help, and
  covered by the tests that check every choice has its CSS.
- A change to a flow updates the help and this document in the same commit.
