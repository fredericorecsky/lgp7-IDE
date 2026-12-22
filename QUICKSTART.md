# LGP7 IDE — quickstart

From nothing to LGP7 IDE open in the browser. Needs Python 3.11 or newer, [uv](https://docs.astral.sh/uv/),
git and make, on macOS or Linux (Windows untested; under WSL as on Linux).

## 1. Get it and install

From a downloaded archive:

```
tar -xzf lgp7-ide-*.tar.gz     # the version is in the file name; see editor/__init__.py
cd lgp7-ide-*
```

Or from its git repository:

```
git clone <repository URL> editor
cd editor
```

Then, either way:

```
make check-requirements   # what this machine has and what is missing, for the editor and each plugin; changes nothing
make venv                 # creates .venv and installs the one dependency, hash-checked
```

`make check-requirements` lists every requirement as `ok`, `missing` (the editor needs it), `warn` (an enabled plugin
is short of something) or `off` (a plugin not enabled), each with what to do. Run it again any time.

## 2. Point it at your work

Nothing to write by hand: on the first `make run` there is no `settings.user.toml` yet, and the page says so. It
asks for the folder that holds your git checkouts (browse from your home folder, or type a path and press Enter),
then writes `settings.user.toml` with it:

```toml
# settings.user.toml
roots = ["/Users/you/projects"]   # every git checkout below the first folder becomes a worktree
```

The editor searches nothing before that choice; **Worktree → Change the root** changes it later. Everything else in
`settings.toml` (every key commented) can be set in the same file, for example:

```toml
max_depth = 3                  # how many folder levels below the root are searched
exclude = ["node_modules"]     # folder names never searched
directories = []               # plain folders under the root to list too (no git)
port = 8765                    # pick another if something already uses it
```

## 3. Run

```
make run                  # starts the editor in the background and opens it in the browser
```

What opens: with Chromium or Chrome installed, the editor as one window of its own (`--app`), running on a
dedicated browser profile (`--user-data-dir` under the OS's data home, e.g. `~/.local/share/lgp7-ide`): no cookies,
storage or extensions shared with your main browser, nothing of the profile in the repo. Without one, a tab in the
default browser. Either way the URL is `http://127.0.0.1:8765` (the port from the settings). The first time, a
**Welcome** dialog says no settings were found and asks for the folder of your git checkouts (step 2); after that,
the editor opens on its worktrees: the worktree picker and file tree on the left, the action screen on the right.
`make serve` (or `NO_BROWSER=1 make run`) starts it without opening any browser — for using it from another
machine over the network, open the printed URL (http://<this machine's address>:8765) there. Then:

```
make status               # running or not
make logs                 # follow its log (editor.log)
make stop                 # stop it
```

A change in `settings.toml` or `settings.user.toml` needs `make stop && make run`. Deleting `settings.user.toml`
brings the first-run question back.

## 4. First steps in the browser

- Pick a worktree at the top left; its files appear below.
- Click a file: it opens in a tab. Click the active tab again to see the file's **Info**.
- **Files → Changed only** shows what git sees changed; a click opens the diff. In this mode, **Alt+A** stages the
  open file and opens the next one to review.
- **Worktree → Help** explains everything else.

## 5. Optional: more plugins

Most plugins are on by default. Five need setting up (see `settings.toml`, `[plugins]`):

```
make plugins-venv         # ruff, pglast (sql), yamllint, in .venv-plugins, hash-checked
```

Then add them to `settings.user.toml` and restart:

```toml
[plugins]
enabled = [
    "python_syntax", "json_files", "xml_files", "csv_files", "makefile", "web", "images", "pdf", "archives",
    "numpy_files", "parquet", "certificates", "ssh_keys", "terraform", "terraform_plan", "dockerfile", "compose",
    "ruff", "sql", "yaml_lint",
]

[plugins.ruff]
binary = ".venv-plugins/bin/ruff"

[plugins.sql]
python = ".venv-plugins/bin/python"

[plugins.yaml_lint]
python = ".venv-plugins/bin/python"
```

`dependencies` (PyPI lookups) and `github` (needs `gh`) go in the same list when wanted.

## 6. Optional: an LLM over MCP

```
make mcp-config           # a client configuration (JSON) with the URL and the token filled in
```

Put it where your MCP client keeps its servers, then reconnect the client. `make mcp-token-new` replaces the token
(restart the editor afterwards). How it works beside an LLM harness: [docs/mcp.md](docs/mcp.md).

## Where things live

| File | What | In git |
|---|---|---|
| `settings.toml` | defaults, commented | yes |
| `settings.user.toml` | your values | no (ignored) |
| `local.mk` | Makefile values for this machine (venv places) | no (ignored) |
| `.mcp-token` | the MCP token | no (ignored) |
| `editor.log`, `.editor.pid` | the running editor's log and process id | no (ignored) |
