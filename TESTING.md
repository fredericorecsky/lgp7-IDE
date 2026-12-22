# Testing a release tarball

Thanks for testing LGP7 IDE. On macOS or Linux you need:

- Python 3.11 or newer
- [uv](https://docs.astral.sh/uv/)
- git
- make

Then:

```
tar -xzf lgp7-ide-*.tar.gz     # the version is in the file name; see editor/__init__.py
cd lgp7-ide-*
make check-requirements   # says what this machine has and what is missing; changes nothing
make venv                 # creates .venv and installs the one dependency, hash-checked
make run                  # starts the editor and opens http://127.0.0.1:8765 in the browser
```

On the first run the page asks which folder holds your git checkouts; pick one and it writes
`settings.user.toml` (local, git-ignored). `NO_BROWSER=1 make run` starts without opening a browser.

While testing:

```
make status               # running or not
make logs                 # follow the log
make stop                 # stop it
make test                 # run the test suite (plugin tests skip without make plugins-venv)
```

Worth trying: pick a worktree, open files, diffs (Files → Changed only; Alt+A stages the open file and opens the
next), the Markdown preview, a file's Info view, Worktree → Help.

When reporting: what you tried, what happened vs what you expected, and the output of `make check-requirements`.
Full guide: [QUICKSTART.md](QUICKSTART.md), in-app help, [docs/help.md](docs/help.md).

The tarball contains only the source: the MCP token, log, pid and `settings.user.toml` are created locally on first
run and are never in the archive.
