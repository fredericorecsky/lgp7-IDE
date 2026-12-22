# LGP7 IDE

LGP7 IDE ("Ludicrous Good Phone 7" IDE) is a local code viewer and editor for one person, in the browser, served
from 127.0.0.1. It lists every git checkout (worktree) under a root folder, shows one at a time as a file tree with
git marks, and opens files, diffs and blame in tabs. Server-side plugins check code while it is typed and describe
files of many kinds. An MCP endpoint lets an LLM tool see what is open and read the notes left for it.

It is made for a calm pace: write, review and version here; run, test and debug in a terminal or the tool you
prefer. It has no run button or debugger on purpose. Plugins extend the reading side, as viewers and follow-ups
to those other steps. Why, and how the interface follows from it: [DESIGN.md](DESIGN.md).

Python standard library behind the page, vanilla JavaScript in it, no build step. Version 0.9.0.

## Versioning

Semantic Versioning (https://semver.org), in one place: `__version__` in
[editor/__init__.py](editor/__init__.py) — `MAJOR.MINOR.PATCH`. MAJOR for a breaking change
(a settings key removed, the API or UI contract changed), MINOR for new features, backwards
compatible (0.8 → 0.9.0), PATCH for fixes only. The Makefile reads that line for `make dist`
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
- **Appearance**: a skin for the page (Ludicrous Good Phone 7 by default, or plain), editor colour themes per
  light/dark mode, code and panel fonts, which side previews show on (left or right), configurable shortcuts.

The help, in the app (Worktree → Help) and in [docs/help.md](docs/help.md), covers every behaviour.

## Security model

- Listens on 127.0.0.1 only; every request is checked for host, origin and fetch site; API calls need a custom
  header, so other sites cannot drive it.
- The page loads nothing from the internet: CodeMirror, Mermaid, themes and fonts are vendored and checked
  against recorded SHA-256 sums (`make vendor-check`). Content Security Policy forbids anything else.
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
- Optional, per plugin: `ruff`, `pglast` and `yamllint` (installed by `make plugins-venv`), `terraform`,
  `docker`, `openssl`, `ssh-keygen`, `gpg`, `pdfinfo`, `gh`. The plugins enabled by default need none of them to
  start: a missing program is reported in the Info view.

## Run

```
make venv                 # the editor's venv (.venv), its one dependency installed hash-checked
make run                  # starts it in the background and opens it in the browser; make status, make stop, make logs
make serve                # starts it without any browser window — remote use: open the printed URL from another machine
make plugins-venv         # optional: the plugins' packages in .venv-plugins, hash-checked
```

`make serve` (or `NO_BROWSER=1 make run`) only starts it (http://127.0.0.1:8765 by default). Step by step, with your own settings:
[QUICKSTART.md](QUICKSTART.md). Testing a downloaded tarball instead: [TESTING.md](TESTING.md).

## Settings

- `settings.toml`: the defaults, every key commented: root folder, scan depth, excluded and plain folders,
  port, plugins and their options, appearance, shortcuts.
- `settings.user.toml` (git-ignored): local values, overriding `settings.toml` key by key. The first run writes
  it: without it, the page asks for the folder holding the git checkouts (`roots`; the first is used) and
  nothing is searched before. The Appearance dialog writes there too. Every shipped plugin is listed in
  `settings.toml`; most are enabled by default. Turning on the ones that need setting up, with the plugins' venv
  from `make plugins-venv` (an `enabled` list here replaces the default one):

  ```toml
  roots = ["~/projects"]

  [plugins]
  enabled = [
      "python_syntax", "json_files", "xml_files", "csv_files", "makefile", "web", "images", "pdf", "archives",
      "numpy_files", "parquet", "certificates", "ssh_keys", "terraform", "terraform_plan", "dockerfile",
      "compose", "ruff", "yaml_lint", "sql", "dependencies",
  ]

  [plugins.ruff]
  binary = ".venv-plugins/bin/ruff"

  [plugins.yaml_lint]
  python = ".venv-plugins/bin/python"

  [plugins.sql]
  python = ".venv-plugins/bin/python"
  ```

- `local.mk` (git-ignored): Makefile variables for this machine, such as `VENV` and `PLUGINS_VENV` (where the
  venvs live) and `LOCK_EXEMPT`.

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
`close_tab`.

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

Writing a plugin: [docs/plugins.md](docs/plugins.md).

## Development

```
make check-requirements   # what the editor and each plugin need, and what this machine has
make test                 # the tests (plugin tests needing the plugins venv skip without it)
make lock                 # re-pin the editor's dependency with hashes (requirements.in -> requirements.txt)
make plugins-lock         # the same for the plugins' packages
make vendor               # download CodeMirror, Mermaid and the fonts again; make vendor-check verifies them
make dist                 # tar the editor for sharing: lgp7-ide-0.9.0.tar.gz, no local or secret files inside
make help                 # every target
```

Layers, rules and the UI's conventions: [GUIDELINES.md](GUIDELINES.md). The interface, its flows and its look:
[DESIGN.md](DESIGN.md). Contributing:
[CONTRIBUTING.md](CONTRIBUTING.md).

## Licences

The editor's own code is under the GNU General Public License v3.0: [LICENSE](LICENSE). Vendored third-party code
and fonts keep their licences, listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
