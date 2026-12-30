// A terminal tab: xterm.js (vendored, loaded on first use) in the view. Input goes to the server as base64 PUTs,
// output arrives on the page's ONE SSE stream (events.js — a long poll per terminal would exhaust the browser's
// six HTTP/1.1 connections per host and stall every other request) and is written to xterm; resize follows the
// view's size with the fit addon plus a TIOCSWINSZ PUT. Closing the tab only detaches: the shell keeps running
// (onClose below), and the only way to end it is the Terminals page. A click on the active tab cycles to an Info
// view of the connection (id, pid, cwd, size, environment, machine) and back.

import { element } from '/static/vendor/lgp7/js/index.js';
import { termInfo, termInput, termOutput, termResize } from './api.js';
import { onTerm } from './events.js';
import { infoView } from './views.js';

let xtermPromise = null;

function loadScript(src) {
  return new Promise((resolve, reject) => {
    const script = document.createElement('script');
    script.src = src;
    script.onload = resolve;
    script.onerror = () => reject(new Error(`could not load ${src}`));
    document.head.append(script);
  });
}

function loadXterm() {
  if (!xtermPromise) {
    xtermPromise = (async () => {
      const css = document.createElement('link');
      css.rel = 'stylesheet';
      css.href = '/static/vendor/xterm.css';
      document.head.append(css);
      await loadScript('/static/vendor/xterm.js');
      await loadScript('/static/vendor/addon-fit.js');
      await loadScript('/static/vendor/addon-canvas.js');
      // the addons' UMD builds assign their module object to the global: window.FitAddon.FitAddon is the class
      return { Terminal: window.Terminal, FitAddon: window.FitAddon.FitAddon ?? window.FitAddon, CanvasAddon: window.CanvasAddon.CanvasAddon ?? window.CanvasAddon };
    })();
  }
  return xtermPromise;
}

// The terminal's colours are the page's: the design language lives in CSS, the theme reads it once at open.
function theme() {
  const style = getComputedStyle(document.documentElement);
  const read = (name, fallback) => (style.getPropertyValue(name).trim() || fallback);
  return {
    background: read('--panel', '#000000'),
    foreground: read('--fg', '#d4d4d4'),
    cursor: read('--accent', '#ffffff'),
    selectionBackground: read('--line', '#444444'),
  };
}

export async function termView(id) {
  const { Terminal, FitAddon, CanvasAddon } = await loadXterm();
  const style = getComputedStyle(document.documentElement);
  const host = element('div', { class: 'term-host' });
  const term = new Terminal({
    theme: theme(),
    cursorBlink: true,
    fontFamily: style.getPropertyValue('--code-font').trim() || 'monospace',
    fontSize: Number(style.getPropertyValue('--code-font-size').trim()) || 13,
    rendererType: 'canvas',
    allowProposedApi: true,
  });
  // The canvas renderer: the DOM renderer sets inline styles per cell, which the page's CSP (style-src 'self')
  // refuses; a canvas draws the cells without any.
  term.loadAddon(new CanvasAddon());
  const fit = new FitAddon();
  term.loadAddon(fit);
  term.open(host);
  fit.fit();
  term.focus();

  term.onData((data) => {
    // xterm hands UTF-8 text; the server wants bytes for the PTY.
    const bytes = new TextEncoder().encode(data);
    termInput(id, btoa(String.fromCharCode(...bytes))).catch(() => {});
  });

  // Output arrives on the page's one SSE stream (events.js); this view just registers for its terminal. `after` is
  // this view's cursor into the terminal's buffer: an event's `at` minus its chunk length must equal it, else
  // a chunk was dropped on the stream and the gap is resynced with the per-terminal endpoint.
  let after = 0;
  let done = false;
  const decoder = new TextDecoder();
  const writeChunk = (b64) => {
    if (b64) term.write(decoder.decode(Uint8Array.from(atob(b64), (c) => c.charCodeAt(0)), { stream: true }));
  };
  const exited = () => {
    if (done) return;
    done = true;
    off();
    term.write('\r\n\x1b[2m[process exited]\x1b[0m\r\n');
  };
  const gone = () => {
    if (done) return;
    done = true;
    off();
    term.write('\r\n\x1b[2m[terminal is gone — the editor restarted]\x1b[0m\r\n');
  };
  const resync = () => {  // the terminal's buffer, from our cursor, via the per-terminal endpoint
    termOutput(id, after)
      .then((out) => { if (out.at >= after) { after = out.at; writeChunk(out.chunk); } if (!out.alive) exited(); })
      .catch((error) => { if (error.status === 404 || error.status === 400) gone(); });
  };
  // Open: replay only the TAIL of the kept buffer — an idle terminal shows its prompt immediately, and a
  // restored tab whose terminal died (the editor restarted while the window was closed) gets the 404 at once.
  // The bus only carries NEW events, so without this the view would hang black until the shell next outputs.
  // Replaying the whole kept buffer (up to 4 MB) in one write would block the page for tens of seconds on a
  // busy terminal — keys typed meanwhile would all paint at once when it ends.
  const TAIL_BYTES = 128 * 1024;
  termOutput(id, Number.MAX_SAFE_INTEGER, 0)  // probe: where the buffer ends (empty chunk, no wait)
    .then((probe) => termOutput(id, Math.max(0, probe.at - TAIL_BYTES), 0)
      .then((out) => {
        if (out.at >= after) { after = out.at; writeChunk(out.chunk); }
        if (!out.alive || !probe.alive) exited();
      }))
    .catch((error) => { if (error.status === 404 || error.status === 400) gone(); });
  const off = onTerm(id, (ev) => {
    if (ev.reset) { resync(); return; }  // the editor restarted: the id and buffer may be gone
    const bytes = ev.chunk ? atob(ev.chunk).length : 0;
    if (ev.chunk && ev.at - bytes === after) {
      writeChunk(ev.chunk);
      after = ev.at;
    } else if (ev.chunk) {
      resync();  // a gap: the bus dropped old events
    } else {
      after = ev.at;
    }
    if (!ev.alive) exited();
  });

  const termPane = element('div', { class: 'pane term-pane' }, host);
  const viewEl = element('div', { class: 'view' }, termPane);
  // Observe the stable view, not the host (whose size the terminal itself changes — that would loop), and tell
  // the server only when the cell count actually changed (every TIOCSWINSZ makes the shell redraw).
  let lastCols = 0;
  let lastRows = 0;
  const observer = new ResizeObserver(() => {
    fit.fit();
    if (term.cols !== lastCols || term.rows !== lastRows) {
      lastCols = term.cols;
      lastRows = term.rows;
      termResize(id, term.cols, term.rows).catch(() => {});
    }
  });
  observer.observe(viewEl);

  // The Info view: the connection's facts as sections, in the same layout as a file's information. Fetched again
  // each time it shows (alive and size can change while the tab sits in the background).
  let info = null;
  let showing = 'term';
  async function loadInfo() {
    const facts = await termInfo(id);
    const rows = (title, pairs) => ({ title, rows: pairs.map(([key, value]) => [key, String(value)]), text: null });
    return infoView({
      general: [
        rows('Terminal', [['Id', facts.id], ['Process', facts.pid], ['Running', facts.alive ? 'yes' : 'no — the shell exited'], ['Working folder', facts.cwd], ['Size', `${facts.cols} × ${facts.rows} cells`]]),
        rows('Environment', Object.entries(facts.env)),
        rows('Machine', [['OS', facts.os], ['Python', facts.python]]),
      ],
      plugins: [],
      problems: [],
    });
  }
  async function cycle() {
    if (showing === 'term') {
      showing = 'info';
      try {
        const fresh = await loadInfo();
        if (info) info.element.replaceWith(fresh.element);
        else viewEl.append(fresh.element);
        info = fresh;
      } catch {
        showing = 'term';  // gone (the editor restarted): stay on the terminal view
      }
    } else {
      showing = 'term';
    }
    termPane.hidden = showing !== 'term';
    if (info) info.element.hidden = showing !== 'info';
    (showing === 'term' ? { onShow: () => { fit.fit(); term.focus(); } } : info).onShow();
    return showing === 'info' ? 'info' : 'term';
  }

  return {
    element: viewEl,
    isDirty: () => false,
    save: async () => true,
    onShow: () => { if (showing === 'term') { fit.fit(); term.focus(); } else info?.onShow(); },
    // The term_wrap shortcut: flip xterm's wordWrap on the live terminal; answers the new state.
    toggleWrap: () => {
      term.options.wordWrap = !term.options.wordWrap;
      return term.options.wordWrap;
    },
    cycle,
    onClose: () => {
      // Detach only: the shell keeps running; the Terminals page is where a terminal is killed.
      off();
      observer.disconnect();
      term.dispose();
    },
  };
}
