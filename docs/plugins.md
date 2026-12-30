# Plugins

Server-side Python modules that act on what the editor does: check or format a file before it is saved, react
to events (a file read or saved, a commit), and report problems shown in the editor. The contract is
`editor/plugin_api.py` (API version 1); the loop that runs plugins is `editor/plugins.py`.

## Enabling

`settings.toml` lists every shipped plugin: those that need nothing installed (or report a missing program in the
Info view) are enabled by default; `ruff`, `sql`, `yaml_lint`, `dependencies` and `github` are listed, off, until
set up. To change the set, `settings.user.toml` gives its own list, which replaces the default one:

```toml
# settings.user.toml
[plugins]
enabled = ["python_syntax", "json_files", "ruff", "my_own"]   # loaded and run in this order
hook_timeout_sec = 10

[plugins.ruff]                        # a plugin's own table, passed to it as api.settings
binary = ".venv-plugins/bin/ruff"
```

Only listed plugins are imported. A name must be a Python identifier in lower case and match a file in
`plugins_user/` (your own, git-ignored like `settings.user.toml`) or `plugins/` (the shipped ones); the user
folder wins, so your `ruff.py` shadows the shipped `ruff`. To add your own plugin: drop `my_own.py` in
`plugins_user/`, add `"my_own"` to `enabled` here (or toggle it in the Plugins page, which writes the list for
you) — the Plugins page marks user plugins. Settings are read at start: a change needs a restart. A test
checks that every shipped plugin is listed in `settings.toml`.

## Writing a plugin

A plugin is a module. Its function names are its subscriptions; the editor calls only the functions it defines.

```python
"""Short description. Settings: the keys of [plugins.<name>], or none."""

from editor.plugin_api import Problem, Verdict

LANGUAGES = {'python'}          # optional; without it, every file reaches the plugin


def check(api):                 # optional; at start
    return None if api.which(api.settings.get('binary', 'tool')) else 'tool not found'


def before_save(file, text, api):   # hook
    return Verdict(problems=[Problem(line=1, message='...')])


def on_file_saved(event, api):      # event
    api.report(event.file, [])
```

- `TIMEOUT_SEC` raises the time limit of the plugin's calls above the setting's (for slow answers: network).
- `EXTENSIONS` filters by file extension, for files without a language (images, PDF). With both, a file
  matching either reaches the plugin.
- `file_info(file, api)` answers what the plugin knows of the file for its Info view: a `Section`, a list of
  them, or `None`. It runs when the view opens, with the hook timeout; a failure adds nothing.
- `table(file, limit, api)` answers the file's first `limit` rows as `{columns: [{name, type}], rows: [[value]],
  total, note}` for a binary file's data tab (`GET /api/table`; `GET /api/file` says `table: true` for such files).
  The tab cycles info → data. Values are JSON values (`None` for null); `note` says what was left out.
- `actions(file, api)` lists `(name, label)` pairs the selection menu offers for the file;
  `run_action(name, file, text, lines, api)` runs one on the unsaved text, `lines` being the selected
  `(first, last)` (1-based) or `None`, and answers a `Verdict` whose `text` replaces the editor's (unsaved,
  undoable; nothing is written), or `None` when nothing changes.
- `check(api)` returns `None` when the plugin can run, or the reason it cannot. A reason, or an exception, makes
  the plugin unavailable: it is never called again until restart.
- `LANGUAGES` filters by `file.language` (`editor/languages.py`). Events without a file reach every plugin.
- Plugins import only `editor.plugin_api` from the editor.

## Hooks

`before_save(file, text, api) -> Verdict | None` runs inside `PUT /api/file`, before anything is written.

- Hooks run in `enabled` order. Each receives the text as left by the previous one.
- `Verdict.problems` with an `error` refuses the save: nothing is written, the API answers 422 with the
  problems, and the UI keeps the tab unsaved and shows them. Warnings are shown only.
- `Verdict.text` replaces the text to save (formatters). It is ignored once any hook has refused. The UI loads
  the saved text into the tab.
- A hook's problems replace that plugin's earlier problems for the file.
- A hook that raises or exceeds `hook_timeout_sec` is skipped; the save goes on without it.

## Events

Sent after the API call succeeded, through a queue handled by one worker thread: API calls never wait for
event handlers. A plugin handles an event by defining `on_<name>` with `_` for `.`.

| Event | Sent after | `event.file` | `event.data` |
|---|---|---|---|
| `file.read` | any client (UI, MCP) read a file as text | the file | — |
| `file.changed` | a tab's unsaved text, after 3 s without typing (`PUT /api/changed`); nothing is written | the file | `text` |
| `file.saved` | a save was written | the file | — |
| `file.created` | a new file was created | the file | — |
| `folder.created` | a new folder was created | `None` | `worktree`, `path` |
| `path.deleted` | a file, link or folder was deleted | `None` | `worktree`, `path`, `folder` |
| `git.status` | any client read a worktree's git status (the UI does on every refresh) | `None` | `worktree`, `folder` (its path), `branch` |
| `git.staged` | `git add` of one file, of every tracked change (`git add -u`), or of everything (`git add --all`) | the file, or `None` | `worktree`, and `tracked` or `all` |
| `git.reverted` | one file back to HEAD | the file | — |
| `git.stashed` | one file's changes stashed | the file | — |
| `git.committed` | a commit | `None` | `worktree`, `commit` |
| `view.changed` | the UI published its view | `None` | `worktree`, `tabs`, `active`, `selection`, `unsaved` |

`file.read` also fires when the UI reloads tabs on focus. `view.changed` fires on cursor moves (debounced by the
UI): keep its handler cheap.

## PluginAPI

One instance per plugin, passed as the last argument of every call.

| Member | Use |
|---|---|
| `name`, `settings` | the plugin's name and its `[plugins.<name>]` table (`{}` when absent) |
| `read(file)` | the file's text on disk |
| `which(program)` | the path of a program: as given when it is a path, else from `PATH`; `None` when missing |
| `run(argv, cwd=None, input=None, timeout=30, env=None)` | run a program: no shell, output capped at 1 MB, `TimeoutExpired` raised; `env` adds variables |
| `report(file, problems)` | the plugin's problems for a file, replacing its earlier ones; `[]` clears them |
| `report_worktree(worktree, pull_request)` | the pull request of the worktree's branch (`None`: none), replacing the plugin's earlier one |
| `log(message)` | a line in `editor.log` (under `plugins.<name>`) and in the plugins' log shown in Worktree → Plugins |
| `notify(text)` | a notification bar across the top of the page, headed by the plugin's name, gone after a few seconds; one line (cut at 160 characters), also logged. Not shown when the user turned notifications off (Appearance). For something the user should see now, not for every check: problems go through `report` |

## Data

| Type | Fields |
|---|---|
| `FileInfo` | `worktree`, `path` (inside the worktree, `/`), `absolute`, `language`, `open` (a UI tab shows it) |
| `Problem` | `line`, `message`, `column=1`, `end_line=None` (to end of line), `end_column=None`, `severity='error'` or `'warning'` |
| `Verdict` | `problems=[]`, `text=None` |
| `Event` | `name`, `file`, `data` |
| `Section` | `title`, `rows=[]` (key, value pairs), `text=None` (shown as a block, folded when long) |
| `PullRequest` | `number`, `title`, `state` (`open`, `closed`, `merged`), `url`, `draft=False`, `base=''`, `head=''`, `review=None`, `checks=None` (e.g. `'5 passed, 1 failed'`) |
| `RunResult` | `returncode`, `stdout`, `stderr` |

Lines and columns are 1-based.

## Status

| Status | Meaning |
|---|---|
| `ok` | loaded, working |
| `unavailable` | missing file, import error or failed `check()`: never called |
| `failing` | its last call raised or timed out; cleared by its next successful call |

`GET /api/plugins` and the MCP tool `plugin_status` list them. In the UI, a red dot on the Worktree title marks a plugin that is not `ok`;
Worktree → Plugins lists each one with its message.

## Problems

Kept in memory per file and per plugin; a restart clears them. `GET /api/problems?w=&path=` returns them; the
MCP tool `plugin_problems` returns them for one file or for every file. When a
file's problems or a plugin's status change, the server pushes a command on the UI's SSE stream and the UI fetches
the new state. The editor shows each problem as a wavy underline on its range and a tinted line; the
message appears on hover.

## Worktree metadata

`GET /api/worktree?w=` and the MCP tool `worktree_info` describe a worktree: its branch, its upstream (remote
branch, commits ahead and behind as last fetched; nothing is fetched), its last 3 commits (from git), and its pull
request (from plugins). `PullRequest` is forge-neutral: any plugin may fill it; when several do, the first in
`enabled` order wins. A change sends the UI a command and the action screen redraws.

## Rules

- Plugins are viewers and follow-ups: they describe and check what is in the editor, and can show what another
  tool knows (a build, a pull request, a plan) so its result is read here. The editor does not run, test or debug
  code; keep that in the terminal or the tool made for it, and let a plugin show the outcome. See the pace the
  editor is built for in [DESIGN.md](../DESIGN.md).
- No plugin writes or commits outside the editor's own save: no pushing, no deploying, no changing files, tickets
  or remote state elsewhere. A plugin that reads from a remote (`dependencies`, `github`) only reads.
- Server side only: plugins see `FileInfo`, events and `PluginAPI`, never HTTP or the page.
- Programs run through `api.run`: an argument list, no shell, a timeout.
- A plugin never writes files itself: a formatter returns `Verdict.text`, and the editor writes it.
- A plugin's failure is its status, never the editor's: it must not stop a save or the server.

## Dependencies

- Prefer an external program called through `api.run` (ruff, `terraform fmt`, `bash -n`) over a Python import.
  Its path goes in the plugin's settings; `check()` reports it missing.
- A plugin needing Python packages lists them in `plugins/pyproject.toml`. `cd plugins && uv lock` pins them
  with hashes into `plugins/uv.lock` (no release younger than two weeks); `uv sync --project plugins --locked`
  installs them into the plugins' environment (`plugins/.venv`). Never at runtime, never in the editor's venv.
- The plugin itself stays standard library: it runs a helper script (`plugins/helpers/`) with the plugins'
  environment Python, `-I`, as a separate process (text on stdin, JSON out), so the package never enters the
  server and a crash fails one call. The Python comes from `api.helper_python()`: the plugin's `python` setting
  when set, else `plugins/.venv/bin/python`. When the environment is missing, `api.ensure_helper_env()` runs the
  uv sync once in the background and the plugin reports "preparing its environment" until it is there.

## Shipped plugins

| Plugin | Does | Settings |
|---|---|---|
| `python_syntax` | underlines what does not compile after a pause in typing; refuses a save that does not compile (the editor's Python, no code runs) | none |
| `images` | Info: PNG, GIF, JPEG, WebP facts and EXIF, parsed with the standard library (EXIF Artist and Copyright left out); SVG parsed as XML: size, viewBox, element counts, title and description | `max_bytes` (50000000) |
| `pdf` | Info: pdfinfo's fields (Author left out); without pdfinfo, the version, encryption and an approximate page count | `binary` (`pdfinfo`) |
| `certificates` | Info: each PEM block or a DER file (`.cert` too) through OpenSSL: certificates, requests (self-signature checked), `.modulus` files (the MD5 of a modulus, checked against the certificate, request and key beside it), PKCS #7 bundles (`.p7b`, `.p7c`, `.p7s`: the chain leaf to root, whether it ends in a self-signed root, then each certificate), public keys, and of private keys only public facts; encrypted keys are not opened | `binary` (`openssl`) |
| `terraform` | `.tf`, `.tfvars`, `.hcl`: syntax errors (refuse a save) and unformatted text (warning) while typing and on save; Info: blocks, resource and data types, modules, required versions and providers, what `terraform fmt` would change; `.terraform.lock.hcl`: locked providers, versions, constraints, hash counts. The only command ever run is `terraform fmt -no-color -` on stdin, in a temporary folder, version check off; never init, validate, plan, show or apply. `.tfvars`: names only, no values, no diff | `binary` (`terraform`), `format_on_save` (false) |
| `terraform_plan` | Info: a binary plan (`plan.out`, read as zip and protobuf) or its text output (`plan.out.txt`): summary, each resource's action and reason, output names, the prior state's size, the configuration's files, providers. Runs nothing; never shows a value (plans hold state, variables and sensitive outputs in clear) | `max_member_bytes` (50000000) |
| `dockerfile` | Dockerfiles, read by the plugin (Docker never runs): unknown instructions, no FROM, bad JSON forms, dangling continuations (errors, refuse a save); untagged or latest images, unknown COPY --from stages, MAINTAINER, old ENV form (warnings); Info: stages, base images, ports, ARG and ENV names, USER, WORKDIR, ENTRYPOINT, CMD, HEALTHCHECK; and Docker on this machine, asked read-only (buildx history, image ls/inspect, ps; never build, run, pull or stop): recent builds of this file, their images, the containers on them, base images present | `binary` (`docker`), `docker_state` (true), `builds_checked` (20) |
| `compose` | `compose.yaml`, `docker-compose*.yml`: `docker compose config --no-interpolate` (unsaved text on stdin; nothing starts, builds or pulls) while typing and after a save, as warnings; Info: services (image or build, ports, dependencies, profiles, volumes), networks, volumes, secrets, configs; never environments; and whether the project runs (`docker compose ps --all`, read-only): each container's service, state, status, ports | `binary` (`docker`), `docker_state` (true) |
| `ruff` | Python lint with the worktree's own ruff configuration (quiet without one): violations as warnings while typing, on save and on open, by default only on lines changed against HEAD, as pre-commit hooks often check; Info: configuration used, ruff run against the repository's pinned version, violations by rule, fixable, whether `ruff format` would change the file, ruff's notes on the configuration. Action: "Ruff: fix the selection" (safe fixes, only the changes on the selected lines, into the editor). Runs the worktree's own ruff (`.venv/bin/ruff`, `venv/bin/ruff`), else the plugins environment's (`plugins/.venv/bin/ruff`) or the configured fallback; `--no-cache`, `--fix` only on stdin for the action, never on a file | `binary` (fallback ruff), `scope` (`changed` or `file`), `venvs` (paths tried in the worktree) |
| `dependencies` | Info: requirements files (`requirements*.txt`, `constraints*.txt`, `.in`; `-r`/`-c` followed) and `pyproject.toml` (project, optional, dependency groups, poetry): each package's latest version and age, and for exact pins the known vulnerabilities (merged by CVE, with the fixing versions). Asks PyPI's public JSON API only (vulnerabilities from the PyPA advisory database), names and versions only, in parallel, cached; only when the Info view opens | `skip` (names never asked), `cache_hours` (6), `workers` (8) |
| `makefile` | Info: Makefiles (`Makefile`, `makefile`, `GNUmakefile`, `*.mk`) read as text, make never run: each target with its description (`## text`, or the comments above it up to a usage example), prerequisites, recipe size, phony or not; the default goal, variable names, includes | none |
| `ssh_keys` | Info: SSH public keys (`.pub`), OpenSSH private keys (fingerprinted from their public half; passphrase-protected or not, read from the header; nothing private shown), SSH certificates (`ssh-keygen -L`: key ID, serial, validity and days left, principals, CA, options), `authorized_keys`/`known_hosts` (every key), PGP keys (`gpg --show-keys` in a throwaway home: keys, user IDs, dates, expiry, fingerprints; the user's keyring untouched) | none |
| `archives` | Info: zip family (zip, jar, war, whl, apk, epub, nupkg) from the central directory, never extracted: entries, sizes, ratio, dates, encrypted entries, comment, largest entries, a wheel's METADATA or a jar's manifest; tar (plain or compressed) member lists; a plain `.gz`'s header; entries that would land outside the folder flagged | `max_bytes` (500000000) |
| `numpy_files` | Info: `.npy`/`.npz` array headers read without numpy: dtype, shape, order, data size; object arrays flagged (loading them unpickles) | none |
| `parquet` | Info: the footer read without pyarrow (Thrift compact, decoded generically): rows, row groups, schema with physical and logical types, compression, sizes, creator, metadata keys; no statistics (they hold data values). Table: the first rows (200 by default) of the flat columns — data pages v1/v2 decoded, PLAIN and dictionary encoding, RLE levels, none/snappy/gzip/zstd codecs; nested columns listed in the note, not shown | `max_footer_bytes` |
| `golang` | `*.go`: gofmt parse errors while typing and on open (errors refuse a save); Info: package, functions, imports, whether gofmt would reformat. Without gofmt the plugin says so and never runs | `gofmt` |
| `c_cpp` | `*.c`, `*.h`, `*.cc`, `*.cpp`, `*.cxx`, `*.hpp`, `*.hh`: gcc/clang `-fsyntax-only` on the text on stdin while typing and on open (errors refuse a save, `-Wall` warnings shown; a `.h` is checked as C++ when it mentions class, namespace or template); Info: includes, defines, compiler, result. Without a compiler the plugin says so | `cc` (first of gcc, clang, cc) |
| `lua` | `*.lua`: `luac -p` on the text (in a temp file outside the worktree) while typing and on open; parse errors refuse a save; Info: top-level names, calls. Without luac the plugin says so | `luac` |
| `kotlin` | `*.kt` (`*.kts` gradle scripts skipped): kotlinc on the text in a temp file, with a long timeout; compile errors refuse a save; Info: package, declarations, imports. Without kotlinc the plugin says so | `kotlinc` |
| `helm` | YAML inside a Helm chart (a folder with a Chart.yaml above): `helm lint` for the Chart.yaml and the chart's other YAML, `helm template -s` for one template, parse errors mapped back to the file's lines; errors refuse a save; Info: chart name/version, templates, or the chart a template belongs to. Without helm the plugin says so | `helm` |
| `k8s_yaml` | `*.yaml` that is not templated and not inside a Helm chart: `kubectl apply --dry-run=client --validate=false -f -` while typing and on open, as warnings (a client dry-run needs a reachable cluster for discovery; without one nothing is reported); Info: the resources found, whether kubectl could check | `kubectl` |
| `android` | Android projects, read with the standard library, nothing built: `AndroidManifest.xml` (package, permissions, components, SDK from the manifest), `*.gradle`, `*.gradle.kts`, `settings.gradle.kts` (namespace, minSdk, targetSdk, compileSdk, plugins, whether `gradlew` is in the worktree) | none |
| `csv_files` | Info: CSV/TSV delimiter, header and column names, rows, columns, uneven rows, empty cells | `max_bytes` |
| `json_files` | JSON syntax while typing and on open (never blocks a save), comments allowed in tsconfig, jsconfig, devcontainer, `.vscode/*.json`, `.jsonc`; JSON Lines per line; Info: shape, keys, depth, GeoJSON features, package.json scripts, `$schema` | none |
| `xml_files` | XML well-formedness while typing and on open (never blocks a save); Info: root, namespaces, size, leading comment; WSDL 1.1/2.0 services and endpoints, bindings (SOAP 1.1/1.2, style), operations and messages, schemas; XSD namespace, elements, types, imports; SVG size and scripts. Nothing fetched; entity declarations not expanded | `max_bytes` |
| `yaml_lint` | yamllint (plugins venv, separate process) while typing and on open: syntax errors as errors, style as warnings, never blocks a save; the repo's `.yamllint`, else the relaxed preset; Info: documents and top-level keys (safe loader), GitHub workflow detected; templated YAML not checked | `python` (the plugins' venv Python) |
| `sql` | PostgreSQL syntax while typing and on save (errors refuse a save) with PostgreSQL 18's own parser (pglast 8, in the plugins' venv, run as a separate process); Info: parser version, statements and their kinds, placeholders. psql meta-commands skipped; `{name}` placeholders filled for the parse; Jinja/dbt templates not checked | `python` (the plugins' venv Python) |
| `web` | Info: CSS and JS/TS counts (rules, selectors, colours, functions, imports, exports, minified or not) | none |
| `github` | the pull request of the worktree's branch, through the user's `gh` (asked on `git.status`, again when the branch changes or after `refresh_sec`); unavailable when `gh` is missing or not logged in | `binary` (`gh`), `refresh_sec` (60) |
