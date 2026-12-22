# How the walkthrough screenshots are made

`walkthrough/*.png` are real screenshots of the editor, taken headlessly — no mock-ups. Re-take
them from the repo root with:

```
make walkthrough        # = .venv/bin/python walkthrough/shoot.py
```

Needs `make venv` once and Chromium or Chrome installed. Python stdlib only otherwise: the script
drives the browser over the DevTools protocol (CDP) with a hand-rolled WebSocket client, so there
is nothing to pip-install. `walkthrough/shoot.py --help` lists the options (`--out`, `--base`,
`--port`, `--welcome-port`, `--keep`).

## The recipe

1. **Two editor instances** run from throwaway copies of the repo in a temp dir, so the real
   `settings.user.toml` is never touched:
   - the *main* one on `--port` (default 8766) with `roots = [<base>]` (`<base>` defaults to
     `~/Desktop`), so the worktree picker lists the checkouts under it;
   - a *welcome* one on `--welcome-port` (default 8767) **without** `settings.user.toml`, so it
     starts on the first-run "choose the base folder" dialog (shot `03-welcome.png`).
2. **One headless Chromium**: `chromium --headless=new --remote-debugging-port=<port>
   --user-data-dir=<one temp profile> --window-size=1440,900 about:blank`. The page is driven via
   `Target.createTarget` + `Target.attachToTarget` (flatten) on the browser endpoint
   `http://127.0.0.1:<port>/json/version`, then `Page.navigate`, `Runtime.evaluate` (clicking
   menus `#worktree-title` / `#files-title`, the `#tree`, the `#tabs`, the commit box, the
   CodeMirror selection context menu) and `Page.captureScreenshot` at
   `Emulation.setDeviceMetricsOverride` 1440x900.
3. **Dark mode** is set with `localStorage.setItem('mode', 'dark')` *before* a reload, so
   `loadAppearance` applies the dark editor theme on load; shots `16-light.png` switches back
   through the Appearance page select.
4. **A demo checkout** `zz-walkthrough-demo` (one commit, then two modified files) is created under
   `<base>/github.com` when missing — that is what the changed-only / diff / commit-box /
   selection-menu / note shots (`10`–`13`) are taken of. The main shots use the `lgp7-ide`
   checkout under `<base>/github.com` (cloned from this repo when missing, with `walkthrough.md`
   and `walkthrough/` copied in for shot `17`).
5. **Leak check**: after every shot the page text is scanned for `/home/...` paths that should
   not be visible in a screenshot.

Shot order and file names follow `walkthrough.md` (01 main … 17 walkthrough preview).

## Disk-space postmortem (why the machine almost died)

Each headless Chromium launch with a fresh `--user-data-dir` leaves a full browser profile
(~140 MB) behind, and its shader/code cache goes to `~/.cache/chromium` regardless of
`--user-data-dir`. The first session launched one fresh profile per attempt — 31 profiles in
`/tmp` (`lgp7-cdp*`, `chrome-dbg*`, `chrome-shots*`, plus `…scoped_dir.*`) plus cache-only
profiles in `~/.cache/chromium` — about **9.5 GB** on a 191 GB disk that was already 95% full.

`shoot.py` fixes that: exactly **one** temp profile per run, removed in a `finally` block
(`--keep` keeps it for debugging), and the throwaway server copies too. To clean up an old
session by hand: kill the leftover headless browser, then delete `/tmp/lgp7-*` / `chrome-*` /
`.org.chromium.Chromium.scoped_dir.*` profiles and the cache-only profiles under
`~/.cache/chromium` — never `~/.config/chromium` (the main browser's live profile) or the
editor's own profile under `~/.local/share/lgp7-ide`.
