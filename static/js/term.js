// A terminal tab: xterm.js (vendored, loaded on first use) in the view. Input goes to the server as base64 PUTs,
// output comes back on a long poll (the same pattern as commands) and is written to xterm; resize follows the
// view's size with the fit addon plus a TIOCSWINSZ PUT. Closing the tab only detaches: the shell keeps running
// (onClose below), and the only way to end it is the Terminals page. A click on the active tab cycles to an Info
// view of the connection (id, pid, cwd, size, environment, machine) and back.

import { element } from './dom.js';
import { termInfo, termInput, termOutput, termResize } from './api.js';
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

  let after = 0;
  let running = true;
  const decoder = new TextDecoder();
  async function poll() {
    while (running) {
      try {
        const out = await termOutput(id, after);
        after = out.at;
        if (out.chunk) term.write(decoder.decode(Uint8Array.from(atob(out.chunk), (c) => c.charCodeAt(0)), { stream: true }));
        if (!out.alive) {
          running = false;
          term.write('\r\n\x1b[2m[process exited]\x1b[0m\r\n');
        }
      } catch (error) {
        if (error.status === 404 || error.status === 400) {
          running = false;
          term.write('\r\n\x1b[2m[terminal is gone — the editor restarted]\x1b[0m\r\n');
        } else {
          await new Promise((resolve) => setTimeout(resolve, 1000));
        }
      }
    }
  }
  poll();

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
      running = false;
      observer.disconnect();
      term.dispose();
    },
  };
}
