# Testing a release tarball

Thanks for testing LGP7 IDE. On macOS or Linux you need:

- Python 3.11 or newer
- [uv](https://docs.astral.sh/uv/)
- git

Then:

```
tar -xzf lgp7-ide-*.tar.gz     # the version is in the file name; see editor/__init__.py
cd lgp7-ide-*
./lgp7 check              # says what this machine has and what is missing; changes nothing
./lgp7 start              # uv creates .venv from uv.lock; then it opens http://127.0.0.1:8765 in the browser
```

On the first run the page asks which folder holds your git checkouts; pick one and it writes
`settings.user.toml` (local, git-ignored). `./lgp7 start --no-open` starts without opening a browser.

While testing:

```
./lgp7 status             # running or not
./lgp7 logs               # follow the log
./lgp7 stop               # stop it
python -m unittest discover -s tests -t .    # the test suite (plugin tests skip without plugins/.venv)
```

Worth trying: pick a worktree, open files, diffs (Files → Changed only; Alt+A stages the open file and opens the
next), the Markdown preview, a file's Info view, Worktree → Help.

When reporting: what you tried, what happened vs what you expected, and the output of `./lgp7 check`.
Full guide: [QUICKSTART.md](QUICKSTART.md), in-app help, [docs/help.md](docs/help.md).

The tarball contains only the source: the MCP token, log, pid and `settings.user.toml` are created locally on first
run and are never in the archive.
