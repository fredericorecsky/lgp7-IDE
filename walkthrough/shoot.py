#!/usr/bin/env python3
"""Re-take the walkthrough screenshots (walkthrough/*.png) with headless Chromium over CDP.

How the walkthrough shots are made (see walkthrough/README.md):

1. Two editor instances run from throwaway copies of the repo in a temp dir, so the real
   settings.user.toml is never touched: the "main" one on --port with roots=[--base],
   and a "welcome" one on --welcome-port without settings.user.toml (first-run dialog, shot 03).
2. One headless Chromium (`--headless=new --remote-debugging-port`) with a SINGLE profile in a
   temp dir, removed in a finally block. Never launch one profile per shot: each headless
   profile leaves ~140 MB in /tmp and cache in ~/.cache/chromium — 31 of them filled the disk.
3. The page is driven over the DevTools protocol with stdlib only (no pip install): menus and the
   tree are clicked with Runtime.evaluate, screenshots are Page.captureScreenshot at 1440x900.
   Dark mode is set in localStorage BEFORE the reload so the editor theme follows on load.
4. A demo checkout (zz-walkthrough-demo, one commit + two modified files) is created under
   <base>/github.com when missing, for the changed/diff/commit/note shots.

Run from the repo root:  make walkthrough     (or: .venv/bin/python walkthrough/shoot.py)
Needs Chromium or Chrome installed and the editor's venv (make venv). Stdlib only otherwise.
"""

import argparse
import base64
import json
import os
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import urllib.request
import zlib
import hashlib
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
CHROMIUMS = ('chromium', 'chromium-browser', 'google-chrome', 'google-chrome-stable', 'chrome')


# ---------------------------------------------------------------- minimal WebSocket client (CDP)

class WS:
    """Just enough WebSocket for the Chrome DevTools Protocol: text frames, client-masked."""

    def __init__(self, url):
        hostport, path = url[5:].split('/', 1)
        host, port = hostport.split(':')
        self.s = socket.create_connection((host, int(port)), timeout=15)
        key = base64.b64encode(os.urandom(16)).decode()
        self.s.sendall((f"GET /{path} HTTP/1.1\r\nHost: {hostport}\r\nUpgrade: websocket\r\n"
                        f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        buf = b''
        while b'\r\n\r\n' not in buf:
            buf += self.s.recv(4096)
        _, self.buf = buf.split(b'\r\n\r\n', 1)
        self.id = 0

    def send(self, obj):
        self.id += 1
        obj['id'] = self.id
        data = json.dumps(obj).encode()
        h = bytearray([0x81])
        n = len(data)
        if n < 126:
            h.append(0x80 | n)
        elif n < 65536:
            h.append(0x80 | 126)
            h += struct.pack('>H', n)
        else:
            h.append(0x80 | 127)
            h += struct.pack('>Q', n)
        mask = os.urandom(4)
        h += mask
        self.s.sendall(bytes(h) + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))
        return self.id

    def recv_msg(self, timeout=15):
        self.s.settimeout(timeout)
        while True:
            buf = self.buf
            if len(buf) >= 2:
                op = buf[0] & 0x0f
                masked = buf[1] & 0x80
                ln = buf[1] & 0x7f
                off = 2
                if ln == 126:
                    if len(buf) >= 4:
                        ln = struct.unpack('>H', buf[2:4])[0]
                        off = 4
                    else:
                        ln = None
                elif ln == 127:
                    if len(buf) >= 10:
                        ln = struct.unpack('>Q', buf[2:10])[0]
                        off = 10
                    else:
                        ln = None
                if ln is not None:
                    total = off + (4 if masked else 0) + ln
                    if len(buf) >= total:
                        payload = buf[off + (4 if masked else 0):total]
                        if masked:
                            m = buf[off:off + 4]
                            payload = bytes(b ^ m[i % 4] for i, b in enumerate(payload))
                        self.buf = buf[total:]
                        return op, payload
            chunk = self.s.recv(65536)
            if not chunk:
                raise ConnectionError('closed')
            self.buf += chunk

    def call(self, method, params=None, timeout=20):
        rid = self.send({'method': method, 'params': params or {}})
        while True:
            _, payload = self.recv_msg(timeout)
            msg = json.loads(payload)
            if msg.get('id') == rid:
                if 'error' in msg:
                    raise RuntimeError(msg['error'])
                return msg.get('result', {})


def get_json(url):
    return json.load(urllib.request.urlopen(url, timeout=5))


def free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


def wait_port(port, timeout=30):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        try:
            socket.create_connection(('127.0.0.1', port), timeout=0.5).close()
            return
        except OSError:
            time.sleep(0.2)
    raise RuntimeError(f'nothing answered on 127.0.0.1:{port}')


# ---------------------------------------------------------------- throwaway editor instances

def make_app_dir(tmp, port, base, welcome):
    """A temp copy of the repo (editor/, static/, plugins/, settings.toml) with its own settings.

    The main instance gets settings.user.toml with roots=[base] and the port; the welcome
    instance gets none, so it starts on its first-run folder dialog (shot 03).
    """
    app = Path(tmp) / ('welcome-app' if welcome else 'main-app')
    for name in ('editor', 'static', 'plugins'):
        shutil.copytree(PROJECT_DIR / name, app / name, ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
    shutil.copy2(PROJECT_DIR / 'settings.toml', app / 'settings.toml')
    if not welcome:
        (app / 'settings.user.toml').write_text(f'roots = [{json.dumps(str(base))}]\nport = {port}\n')
    return app


def start_server(app, log):
    env = dict(os.environ, PYTHONPATH=str(app))
    return subprocess.Popen([sys.executable, '-m', 'editor'], cwd=app, env=env,
                            stdout=log, stderr=subprocess.STDOUT)


def make_demo_repo(base):
    """The zz-walkthrough-demo checkout: one commit, then two modified files (changed/diff/commit shots)."""
    demo = Path(base) / 'github.com' / 'zz-walkthrough-demo'
    if (demo / '.git').exists():
        return demo
    g = demo / '.git'
    for d in ('objects/info', 'refs/heads'):
        (g / d).makedirs(parents=True, exist_ok=True)
    (g / 'HEAD').write_text('ref: refs/heads/main\n')
    (g / 'config').write_text('[core]\n\trepositoryformatversion = 0\n\tfilemode = true\n\tbare = false\n')

    def obj(t, content):
        data = ('%s %d\0' % (t, len(content))).encode() + content
        sha = hashlib.sha1(data).hexdigest()
        p = g / 'objects' / sha[:2] / sha[2:]
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(zlib.compress(data))
        return sha

    b1 = obj('blob', b'# demo\n\nhello walkthrough\n')
    b2 = obj('blob', b'def main():\n    print("v1")\n')
    t = obj('tree', b''.join((f'{m} {n}\0'.encode() + bytes.fromhex(s)) for m, n, s in
                             [('100644', 'README.md', b1), ('100644', 'app.py', b2)]))
    ts = int(time.time())
    c = obj('commit', ('tree %s\nauthor demo <demo@local> %d +0000\ncommitter demo <demo@local> %d +0000\n\ninit\n'
                       % (t, ts, ts)).encode())
    (g / 'refs' / 'heads' / 'main').write_text(c + '\n')
    (demo / 'README.md').write_bytes(b'# demo\n\nhello walkthrough\ntodo\n')
    (demo / 'app.py').write_bytes(b'def main():\n    print("v2 walkthrough")\n')
    return demo


def ensure_lgp7_checkout(base):
    """The lgp7-ide checkout the main shots are taken of (with walkthrough.md inside for shot 17)."""
    wt = Path(base) / 'github.com' / 'lgp7-ide'
    if not (wt / '.git').exists():
        subprocess.run(['git', 'clone', str(PROJECT_DIR), str(wt)], check=True)
    for name in ('walkthrough.md', 'walkthrough'):
        src, dst = PROJECT_DIR / name, wt / name
        if not dst.exists():
            (shutil.copytree if src.is_dir() else shutil.copy2)(src, dst)
    return wt


# ---------------------------------------------------------------- the shots

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--out', type=Path, default=PROJECT_DIR / 'walkthrough', help='where the PNGs go')
    ap.add_argument('--base', type=Path, default=Path.home() / 'Desktop',
                    help='worktrees root (roots=[base]); the lgp7-ide and zz-walkthrough-demo checkouts live under <base>/github.com')
    ap.add_argument('--port', type=int, default=8766, help='port of the main editor instance')
    ap.add_argument('--welcome-port', type=int, default=8767, help='port of the first-run (welcome) instance')
    ap.add_argument('--keep', action='store_true', help='keep the temp profile and app dirs (debugging)')
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    base = args.base.expanduser().resolve()

    tmp = tempfile.mkdtemp(prefix='lgp7-shoot-')
    profile = Path(tempfile.mkdtemp(prefix='lgp7-shots-profile-'))  # ONE profile, always removed below
    browser = None
    servers = []
    try:
        make_demo_repo(base)
        ensure_lgp7_checkout(base)

        log = open(os.path.join(tmp, 'servers.log'), 'w')
        main_app = make_app_dir(tmp, args.port, base, welcome=False)
        welcome_app = make_app_dir(tmp, args.welcome_port, base, welcome=True)
        servers.append(start_server(main_app, log))
        servers.append(start_server(welcome_app, log))
        wait_port(args.port)
        wait_port(args.welcome_port)
        BASE = f'http://127.0.0.1:{args.port}'
        WELCOME = f'http://127.0.0.1:{args.welcome_port}'

        binary = next((shutil.which(n) for n in CHROMIUMS if shutil.which(n)), None)
        if not binary:
            raise RuntimeError('no Chromium/Chrome found on PATH')
        cdp_port = free_port()
        browser = subprocess.Popen([binary, '--headless=new', f'--remote-debugging-port={cdp_port}',
                                    '--no-first-run', '--no-default-browser-check',
                                    f'--user-data-dir={profile}', '--window-size=1440,900', 'about:blank'],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        cdp = f'http://127.0.0.1:{cdp_port}'
        for _ in range(100):
            try:
                ver = get_json(cdp + '/json/version')
                break
            except Exception:
                time.sleep(0.2)
        else:
            raise RuntimeError('headless Chromium never answered on the debug port')
        bws = WS(ver['webSocketDebuggerUrl'])

        def call(method, params=None, timeout=20):
            return bws.call(method, params, timeout)

        target = call('Target.createTarget', {'url': 'about:blank'})
        sid = call('Target.attachToTarget', {'targetId': target['targetId'], 'flatten': True})['sessionId']

        def scall(method, params=None, timeout=25):
            return bws.call(method, dict(params or {}, sessionId=sid), timeout)

        scall('Page.enable')
        scall('Runtime.enable')
        scall('Emulation.setDeviceMetricsOverride',
              {'width': 1440, 'height': 900, 'deviceScaleFactor': 1, 'mobile': False})

        def ev(expr):
            r = scall('Runtime.evaluate', {'expression': expr, 'returnByValue': True, 'awaitPromise': True})
            if 'exceptionDetails' in r:
                return 'EXC: ' + json.dumps(r['exceptionDetails'])[:150]
            return r.get('result', {}).get('value')

        leaks = []

        def shot(name):
            s = scall('Page.captureScreenshot', {'format': 'png'})
            data = base64.b64decode(s['data'])
            (args.out / name).write_bytes(data)
            import re
            for m in re.finditer(r'/home/\S+', ev('document.body.innerText') or ''):
                if not m.group(0).startswith('/home/frederico/Desktop/github.com'):
                    leaks.append((name, m.group(0)[:80]))
            print(f'shot: {name}  {len(data)} bytes  mode={ev("document.documentElement.dataset.mode")}')

        def navigate(url):
            scall('Page.navigate', {'url': url})
            time.sleep(3.5)

        def esc():
            ev("document.dispatchEvent(new KeyboardEvent('keydown', {key:'Escape', bubbles:true}))")
            time.sleep(0.4)

        def menu_click(text, sel='.menu-page .menu-item, .menu .menu-item'):
            return ev('''(() => {
              const items = [...document.querySelectorAll(%s)];
              const it = items.find(b => b.textContent.toLowerCase().includes(%s));
              if (it) { it.click(); return 'clicked: ' + it.textContent.trim().slice(0,50); }
              return 'NOT FOUND: ' + items.map(b => b.textContent.trim().slice(0,30)).join(' | ');
            })()''' % (json.dumps(sel), json.dumps(text)))

        def open_menu(btn_id):
            ev("document.getElementById('%s').click()" % btn_id)
            time.sleep(1.0)
            if ev('document.querySelectorAll(".menu-page .menu-item, .menu .menu-item").length') == 0:
                time.sleep(0.8)
                ev("document.getElementById('%s').click()" % btn_id)
                time.sleep(1.0)

        def pick(name):
            print(ev('''(() => { const s = document.getElementById('worktree');
              const o = [...s.options].find(o => o.value === %s || o.value.endsWith('/' + %s));
              if (!o) return 'no option ' + %s; s.value = o.value;
              s.dispatchEvent(new Event('change', {bubbles:true})); return 'picked ' + o.value; })()'''
                    % (json.dumps(name), json.dumps(name), json.dumps(name))))
            time.sleep(2.2)

        def close_tabs():
            ev('''(() => { [...document.querySelectorAll("#tabs .tab button")].forEach(b => b.click()); return 1; })()''')
            time.sleep(0.8)

        def files_menu(entry):
            open_menu('files-title')
            print(menu_click(entry))
            time.sleep(0.8)
            esc()

        def tree_leaf(text):
            return ev('''(() => {
              const leaves = [...document.querySelectorAll("#tree .tree-item")];
              const r = leaves.find(x => (x.querySelector(".name")||{}).textContent === %s || (x.textContent||"").includes(%s));
              if (r) { r.click(); return 'clicked ' + r.textContent.trim().slice(0,40); }
              return 'not found: ' + leaves.map(x => (x.querySelector(".name")||{textContent:"?"}).textContent).slice(0,15).join(' | ');
            })()''' % (json.dumps(text), json.dumps(text)))

        def tree_expand(name):
            return ev('''(() => {
              const rows = [...document.querySelectorAll("#tree [role=treeitem], #tree .row, #tree div")].filter(x => x.textContent.trim());
              const r = rows.find(x => x.textContent.replace(/[▸•✓]/g, "").trim() === %s);
              if (r) { r.click(); return 'expanded ' + %s; }
              return 'nf: ' + rows.map(x => x.textContent.trim().slice(0,20)).slice(0,8).join(',');
            })()''' % (json.dumps(name), json.dumps(name)))

        def cycle_tab():
            ev('''(() => { const t = document.querySelector("#tabs .tab.active"); if (t) t.click(); return 1; })()''')
            time.sleep(1.5)
            return ev('document.querySelector("#tabs .tab.active")?.textContent?.trim().slice(0,40)')

        def cycle_until(word, tries=6):
            for _ in range(tries):
                k = ev('document.querySelector("#tabs .tab.active")?.textContent?.trim().slice(0,40)')
                if k and word in k.lower():
                    return k
                cycle_tab()
            return k

        def click_folder(name):
            return ev('''(() => {
              const items = [...document.querySelectorAll('dialog[open] .folder')];
              const it = items.find(e => e.textContent.trim() === %s);
              if (!it) return 'NOT FOUND: ' + items.map(e => e.textContent.trim()).join(',');
              it.click(); return 'clicked ' + %s;
            })()''' % (json.dumps(name), json.dumps(name)))

        # ---- 03: first run — no settings.user.toml on the welcome instance, folder dialog into github.com
        navigate(WELCOME + '/')
        ev("localStorage.setItem('mode', 'dark')")
        ev("document.documentElement.dataset.mode = 'dark'")
        time.sleep(0.5)
        print(click_folder('Desktop'))
        time.sleep(1.2)
        print(click_folder('github.com'))
        time.sleep(1.2)
        shot('03-welcome.png')

        # ---- main instance, dark mode stored before reload so the theme follows on load
        navigate(BASE + '/')
        ev('localStorage.clear()')
        ev("localStorage.setItem('mode', 'dark')")
        navigate(BASE + '/')
        for _ in range(40):
            n = ev('document.querySelectorAll("#worktree option").length')
            if isinstance(n, int) and n > 3:
                break
            time.sleep(0.5)
        time.sleep(1.5)
        print('mode:', ev('document.documentElement.dataset.mode'))

        pick('lgp7-ide')
        shot('01-main.png')
        open_menu('worktree-title')
        shot('02-worktree-menu.png')
        esc(); esc()

        print(tree_expand('editor'))
        time.sleep(1.0)
        shot('04-tree.png')

        print(tree_leaf('README.md'))
        time.sleep(2.5)
        shot('05-file.png')
        print('cycle ->', cycle_until('preview'))
        shot('07-preview.png')
        print('cycle ->', cycle_until('info'))
        time.sleep(1.5)
        shot('06-info.png')

        files_menu('changed only')
        time.sleep(1.2)
        shot('08-changed.png')
        print(tree_leaf('__init__.py'))
        time.sleep(2.5)
        shot('09-diff.png')

        # ---- demo worktree: commit box, selection menu, LLM note
        pick('zz-walkthrough-demo')
        close_tabs()
        files_menu('changed only')
        time.sleep(0.5)
        shot('10-demo-changed.png')
        print(ev('''(() => { const b = [...document.querySelectorAll("#actions button")].find(x => x.textContent.toLowerCase().includes("stage"));
          if (b) { b.click(); return "clicked " + b.textContent.trim(); } return "no stage btn"; })()'''))
        time.sleep(2.0)
        ev('''(() => { const t = document.getElementById('commit-message'); t.value = 'walkthrough: demo commit';
          t.dispatchEvent(new Event('input', {bubbles: true})); return 'msg set'; })()''')
        time.sleep(0.6)
        shot('11-commit-box.png')

        files_menu('all files')
        time.sleep(0.5)
        print(tree_leaf('app.py'))
        time.sleep(2.5)
        print(ev('''(() => { const w = document.querySelector(".CodeMirror"); const cm = w.CodeMirror; cm.focus();
          cm.setSelection({line:0,ch:0},{line:1,ch:22}); const r = w.getBoundingClientRect();
          window.__pt = {x: Math.round(r.left + r.width/2), y: Math.round(r.top + 80)}; return 'sel set'; })()'''))
        p = json.loads(ev('JSON.stringify(window.__pt)'))
        ev('''(() => { document.getElementById("views").dispatchEvent(new MouseEvent("contextmenu",
          {bubbles:true, cancelable:true, clientX:%d, clientY:%d})); return 1; })()''' % (p['x'], p['y']))
        time.sleep(1.8)
        shot('12-selection-menu.png')
        print(menu_click('llm note'))
        time.sleep(1.5)
        ev('''(() => { const t = document.querySelector("dialog textarea");
          t.value = "why does v2 print differently? read back via MCP list_notes";
          t.dispatchEvent(new Event("input", {bubbles:true})); return 'text set'; })()''')
        time.sleep(0.4)
        shot('13-note-modal.png')
        print(menu_click('leave note', 'dialog button, .modal button'))
        time.sleep(2.0)
        esc(); esc()
        open_menu('worktree-title')
        print(menu_click('notes'))
        time.sleep(1.5)
        shot('14-notes.png')
        esc(); esc()

        open_menu('worktree-title')
        print(menu_click('appearance'))
        time.sleep(1.5)
        shot('15-appearance.png')
        print(ev('''(() => { const s = [...document.querySelectorAll("select")].find(x => (x.getAttribute("aria-label")||"").toLowerCase().includes("light or dark"));
          if (!s) return "no mode select"; s.value = "light"; s.dispatchEvent(new Event("change", {bubbles:true})); return "mode -> light"; })()'''))
        time.sleep(1.5)
        esc(); esc(); esc()
        time.sleep(1.0)
        shot('16-light.png')
        print(ev('''(() => { const s = [...document.querySelectorAll("select")].find(x => (x.getAttribute("aria-label")||"").toLowerCase().includes("light or dark"));
          if (!s) return "none"; s.value = "dark"; s.dispatchEvent(new Event("change", {bubbles:true})); return "mode -> dark"; })()'''))
        time.sleep(1.2)
        esc(); esc(); esc()

        # ---- 17: walkthrough.md preview, all 17 images loaded in the preview iframe
        pick('lgp7-ide')
        close_tabs()
        print(tree_leaf('walkthrough.md'))
        time.sleep(2.5)
        print('cycle ->', cycle_until('preview'))
        time.sleep(2.0)
        for _ in range(20):
            frames = [t for t in get_json(cdp + '/json/list')
                      if t['type'] == 'iframe' and 'preview/markdown' in t['url']]
            if frames:
                ws2 = WS(frames[-1]['webSocketDebuggerUrl'])
                ws2.call('Runtime.enable')
                r = ws2.call('Runtime.evaluate', {'expression': 'JSON.stringify({n: document.images.length, '
                              'loaded: [...document.images].filter(i => i.complete && i.naturalWidth > 0).length})',
                              'returnByValue': True})
                v = json.loads(r['result']['result']['value'])
                print('preview images:', v)
                if v['loaded'] >= 17:
                    break
            time.sleep(1.5)
        shot('17-walkthrough-preview.png')

        print('LEAKS:', json.dumps(leaks))
        print('DONE ->', args.out)
    finally:
        if browser is not None:
            browser.terminate()
            try:
                browser.wait(timeout=5)
            except subprocess.TimeoutExpired:
                browser.kill()
        for p in servers:
            p.terminate()
        if not args.keep:
            shutil.rmtree(profile, ignore_errors=True)
            shutil.rmtree(tmp, ignore_errors=True)
        else:
            print('kept:', profile, tmp)


if __name__ == '__main__':
    main()
