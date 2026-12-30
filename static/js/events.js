// The one stream: GET /api/stream, server-sent events, read with a fetch + ReadableStream (fetch, not
// EventSource, because every /api call needs the X-Editor header). The server pushes every event the moment it
// happens — terminal output (kind 'term') and session commands (kind 'command') — so this page holds ONE
// connection for all of it: HTTP/1.1 allows a browser only six per host, and a long poll per open terminal (plus
// the command channel) would queue every other request behind a 25 s wait.

const RETRY_MS = 1000;

const termHandlers = new Map();  // term id -> (event) => void; event: {id, chunk (base64), at, alive} or {id, reset: true}
const commandHandlers = new Set();
let started = false;
let wasConnected = false;

function dispatch(ev) {
  // term ids arrive as JSON numbers but views register with the tab path (a string): one key type
  if (ev.kind === 'term') termHandlers.get(String(ev.id))?.(ev);
  else if (ev.kind === 'command') for (const handler of commandHandlers) handler(ev);
}

// Starts the stream once, for as long as the page is open; reconnects if the editor restarts (then every term
// view resyncs — its terminal id may be gone — via the per-terminal endpoint, which 404s and says so).
export function startEvents() {
  if (started) return;
  started = true;
  (async () => {
    for (;;) {
      try {
        const res = await fetch('/api/stream', { headers: { 'X-Editor': '1' } });
        if (!res.ok || !res.body) throw new Error('stream ' + res.status);
        if (wasConnected) for (const id of [...termHandlers.keys()]) termHandlers.get(id)?.({ id, reset: true });
        wasConnected = true;
        const reader = res.body.getReader();
        const decoder = new TextDecoder();
        let buf = '';
        for (;;) {
          const { done, value } = await reader.read();
          if (done) break;
          buf += decoder.decode(value, { stream: true });
          let idx;
          while ((idx = buf.indexOf('\n\n')) >= 0) {
            const frame = buf.slice(0, idx);
            buf = buf.slice(idx + 2);
            if (!frame.startsWith('data:')) continue;  // ': ping' keepalive comments
            dispatch(JSON.parse(frame.slice(5).trim()));
          }
        }
      } catch {
        // the stream ended or the editor is down: reconnect (and tell the term views, if this was not the first try)
      }
      await new Promise((resolve) => setTimeout(resolve, RETRY_MS));
    }
  })();
}

// A terminal view registers its handler; returns the unregister function (a tab closing detaches — the shell
// keeps running — so its handler goes with the view).
export function onTerm(id, handler) {
  const key = String(id);
  termHandlers.set(key, handler);
  return () => { if (termHandlers.get(key) === handler) termHandlers.delete(key); };
}

// Commands for the app (open/close a tab, problems, notes changed, ...). Returns the unsubscribe function — a
// view that opens and closes (a page, a tab) unsubscribes when it closes.
export function onCommands(handler) {
  commandHandlers.add(handler);
  return () => { commandHandlers.delete(handler); };
}
