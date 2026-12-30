# LGP7 IDE

LGP7 IDE ("Ludicrous Good Phone 7" IDE) is a local code viewer and editor for one person, in the browser, served
from 127.0.0.1. It lists every git checkout (worktree) under a root folder, shows one at a time as a file tree with
git marks, and opens files, diffs and blame in tabs. Server-side plugins check code while it is typed and describe
files of many kinds. An MCP endpoint lets an LLM tool see what is open and read the notes left for it.

It is made for a calm pace: write, review and version here; run, test and debug in a terminal or the tool you
prefer. It has no run button or debugger on purpose. Plugins extend the reading side, as viewers and follow-ups
to those other steps. Why, and how the interface follows from it: [DESIGN.md](DESIGN.md).

Python standard library behind the page, vanilla JavaScript in it, no build step. Version 0.11.0.

## Versioning

Semantic Versioning (https://semver.org), in one place: `__version__` in
[editor/__init__.py](editor/__init__.py) — `MAJOR.MINOR.PATCH`. MAJOR for a breaking change
(a settings key removed, the API or UI contract changed), MINOR for new features, backwards
compatible (0.8 → 0.9.0), PATCH for fixes only. `python -m editor.dist` reads that line for the sharing
tarballs (`lgp7-ide-<version>.tar.gz`), the MCP endpoint reports it as its server version, and
releases are git tags `v<version>` on the public branch. Bump the one line; never edit the
copies.

## What it does

- **Worktrees and files**: every git checkout under the root (and plain folders), one tree with git marks;
  regular mode lists all files, change mode only the changed ones. Git-ignored entries are dimmed.
- **Tabs**: a file in CodeMirror (about 40 languages), a side-by-side diff against HEAD, git blame, images, PDF,
  audio, video; Markdown beside its preview (Mermaid diagrams, front matter). A click on the active tab cycles
  its views; the last one, **Info**, describes the file.
- **Git without a terminal**: stage a file, every tracked change or everything; commit; commit one file alone;
  stash or revert a file; create and delete files and folders.
- **Disk changes**: open tabs follow edits made elsewhere; unsaved work is never overwritten silently.
- **Plugins**: checks while typing (syntax, lint) shown as underlines; save hooks that can refuse a broken file;
  actions in the selection menu; sections in the Info view. See [docs/plugins.md](docs/plugins.md).
- **LLM notes and MCP**: select text, leave a note for an LLM; any MCP client reads the notes, the open tabs, the
  selection, unsaved text, diffs and plugin findings. It cannot write.
- **Appearance**: the page is the LGP7 design (vendored, always on); editor colour themes per
  light/dark mode, code and panel fonts, which side previews show on (left or right), configurable shortcuts.

The help, in the app (Worktree → Help) and in [docs/help.md](docs/help.md), covers every behaviour.

## Security model

- Listens on 127.0.0.1 only; every request is checked for host, origin and fetch site; API calls need a custom
  header, so other sites cannot drive it.
- The page loads nothing from the internet: CodeMirror, Mermaid, themes and fonts are vendored and checked
  against recorded SHA-256 sums (`python -m editor.vendor --check`). Content Security Policy forbids anything else.
- Paths are confined to the worktree; `.git` is never served or written.
- The Markdown preview runs in a sandboxed frame with no origin and only its own nonce'd scripts.
- MCP needs a bearer token (`.mcp-token`, made on the first start, readable by its owner only) and refuses
  browsers. Its tools read; they never save, create, stage or commit.
- Plugins run on the server. Each one says what it runs and never writes a file itself; outbound requests exist
  only in `dependencies` (PyPI) and `github` (through `gh`). See [SECURITY.md](SECURITY.md).

## Requirements

- Python 3.11 or newer, and [uv](https://docs.astral.sh/uv/)
- git
- macOS or Linux. Windows is untested; under WSL it should work as on Linux.
- Optional, per plugin: `ruff`, `pglast` and `yamllint` (installed by `uv sync --project plugins` into
  `plugins/.venv`), `terraform`,
  `docker`, `openssl`, `ssh-keygen`, `gpg`, `pdfinfo`, `gh`. The plugins enabled by default need none of them to
  start: a missing program is reported in the Info view.

## Run

```
./lgp7 start              # first run: uv creates .venv from uv.lock (hashes checked), then the window opens
./lgp7 status             # running or not (and whether the code on disk changed since: ./lgp7 restart)
./lgp7 stop               # stop it (and its terminals)
./lgp7 logs [-f]          # the log
./lgp7 start --no-open    # no browser window — remote use: open the printed URL from another machine
```

`./lgp7` with no command runs the server in the foreground. `./lgp7 toggle` (one command to bind to a key or
launcher) stops a running editor — restarting it when the code on disk changed — else starts and opens it.
Step by step, with your own settings: [QUICKSTART.md](QUICKSTART.md). Testing a downloaded tarball instead:
[TESTING.md](TESTING.md).

## Settings

- `settings.toml`: the defaults, every key commented: root folder, scan depth, excluded and plain folders,
  port, plugins and their options, appearance, shortcuts.
- `settings.user.toml` (git-ignored): local values, overriding `settings.toml` key by key. The first run writes
  it: without it, the page asks for the folder holding the git checkouts (`roots`; the first is used) and
  nothing is searched before. The Appearance dialog writes there too. Every shipped plugin is listed in
  `settings.toml`; most are enabled by default. Turning on the ones that need setting up, with the plugins'
  environment from `uv sync --project plugins` (an `enabled` list here replaces the default one):

  ```toml
  roots = ["~/projects"]

  [plugins]
  enabled = [
      "python_syntax", "json_files", "xml_files", "csv_files", "makefile", "web", "images", "pdf", "archives",
      "numpy_files", "parquet", "certificates", "ssh_keys", "terraform", "terraform_plan", "dockerfile",
      "compose", "ruff", "yaml_lint", "sql", "dependencies",
  ]

  [plugins.ruff]
  binary = "plugins/.venv/bin/ruff"  # optional: default when plugins/.venv exists

  [plugins.yaml_lint]
  python = "plugins/.venv/bin/python"   # optional: default when plugins/.venv exists

  [plugins.sql]
  python = "plugins/.venv/bin/python"   # optional: default when plugins/.venv exists
  ```

Server settings take effect on restart; appearance and shortcuts apply at once or on reload.

## MCP

Point any MCP client at `http://127.0.0.1:8765/mcp`, HTTP transport, with the header
`Authorization: Bearer <token>`, the token being the content of `.mcp-token`. For clients configured with JSON:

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

How it works beside an LLM harness, and every tool: [docs/mcp.md](docs/mcp.md). The tools: `editor_view`, `unsaved_changes`, `list_notes`, `clear_notes`, `list_worktrees`, `list_folder`,
`git_status`, `read_file`, `file_diff`, `plugin_problems`, `plugin_status`, `worktree_info`, `open_tab`,
`close_tab`, `refresh`.

## Plugins

| Plugin | For | Needs |
|---|---|---|
| `python_syntax` | Python syntax while typing; refuses a save that does not compile | — |
| `ruff` | lint with the project's ruff configuration, fix the selection | ruff (the project's, or the plugins venv) |
| `sql` | PostgreSQL syntax with PostgreSQL's own parser | pglast (plugins venv) |
| `yaml_lint` | YAML syntax and style | yamllint (plugins venv) |
| `json_files` | JSON syntax (comments where allowed, JSON Lines, GeoJSON) | — |
| `xml_files` | XML well-formedness; WSDL, XSD and SVG summaries | — |
| `terraform` | HCL syntax and `terraform fmt`; lock file providers | terraform |
| `terraform_plan` | a saved plan or its text output, never its values | — |
| `dockerfile` | Dockerfile checks; builds, images and containers on this machine | docker (optional) |
| `compose` | Compose validity, services, whether it runs | docker |
| `certificates` | certificates, requests, keys, PKCS #7, modulus checks | openssl |
| `ssh_keys` | SSH and PGP keys, SSH certificates, authorized_keys, known_hosts | ssh-keygen, gpg |
| `dependencies` | latest versions and known vulnerabilities of Python requirements | network (PyPI) |
| `github` | the pull request of the branch | gh |
| `images`, `pdf`, `archives`, `numpy_files`, `parquet`, `csv_files`, `web`, `makefile` | Info view summaries | pdfinfo (optional, for `pdf`) |

Writing a plugin: [docs/plugins.md](docs/plugins.md). Your own plugins go in `plugins_user/` (git-ignored, like
`settings.user.toml`): drop `<name>.py` there and add `"<name>"` to `enabled` in `settings.user.toml` — or just
toggle it in the Plugins page — and it loads, shadowing a shipped plugin of the same name.

## Development

```
./lgp7 check              # what the editor and each plugin need, and what this machine has (changes nothing)
python -m unittest discover -s tests -t .    # the tests (plugin tests skip without plugins/.venv)
uv lock                   # re-pin the editor's dependency (pyproject.toml -> uv.lock; releases 2+ weeks old)
cd plugins && uv lock     # the same for the plugins' packages
python -m editor.vendor   # download CodeMirror, Mermaid, the fonts and the LGP7 design again
python -m editor.vendor --check   # verify them against SHA256SUMS
python -m editor.dist     # tar the editor for sharing: lgp7-ide-<version>.tar.gz, no local or secret files inside
```

Layers, rules and the UI's conventions: [GUIDELINES.md](GUIDELINES.md). The interface, its flows and its look:
[DESIGN.md](DESIGN.md). Contributing:
[CONTRIBUTING.md](CONTRIBUTING.md).

## Licences

The editor's own code is under the GNU General Public License v3.0: [LICENSE](LICENSE). Vendored third-party code
and fonts keep their licences, listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
