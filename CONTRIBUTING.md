# Contributing

## The shape of the code

- Python standard library behind the page; the editor's one dependency is `markdown`. A new dependency needs a
  reason it cannot be avoided.
- Vanilla JavaScript modules in the page, no framework, no build step. Third-party code is vendored and checked
  (`python -m editor.vendor`, `--check`), never loaded from the internet.
- Small modules with one job each. The layers and their rules: [GUIDELINES.md](GUIDELINES.md); the HTTP API's
  contract: the docstring of `editor/api.py`.
- Security rules come first: see [SECURITY.md](SECURITY.md). A change that weakens one is not taken.

## Making a change

1. `make check-requirements` to see what is missing, then `make venv`; `make plugins-venv` for the plugin tests. `make run` and `make test` use the venv by themselves.
2. Change the code, with a test: `tests/` uses `unittest`, no extra packages. `make test` runs everything; plugin
   tests needing the plugins' venv skip without it.
3. Check the page in a browser: `make run`, then the printed URL. Server changes need `make stop && make run`.
4. Update the documents the change makes wrong, in the same commit:
   - a visible behaviour: `docs/help.md`, the user help;
   - a plugin, or the plugin contract: `docs/plugins.md`;
   - a layer, a rule, a setting: `GUIDELINES.md`, `README.md`, `settings.toml` (every key commented);
   - a flow, a skin, a colour or a font: `DESIGN.md`.

## Plugins

A plugin is one module in `plugins/`; [docs/plugins.md](docs/plugins.md) is its contract. It says in its
docstring what it reads, what it runs and what it never does, imports only `editor.plugin_api` from the editor,
and runs programs only through `api.run`. A Python package a plugin needs goes in `plugins/requirements.in` and is
run as a separate process (`plugins/helpers/`), never imported into the editor.

## Dependencies

- Pinned with hashes: `make lock` (the editor) and `make plugins-lock` (plugins), from the `.in` files.
- A new lock takes no release younger than two weeks; a deliberate exception goes in a git-ignored `local.mk` as
  `LOCK_EXEMPT`.

## Writing

Documents are for engineers: impersonal, short, precise. Commit messages say what changed, plainly.
