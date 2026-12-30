// A voidwindo: a small window floating over the page with a draggable title bar,
// text buttons and a close button. The markup is plain HTML the server renders; this
// module only binds behaviour, so it works with any swap mechanism (call
// attachVoidwindos again after new windows enter the DOM, e.g. on htmx:afterSwap):
//
//   <div class="voidwindo-layer" id="…">
//     <div class="voidwindo" id="view-12">
//       <div class="voidwindo-title">
//         <span class="voidwindo-name">…</span>
//         <span class="voidwindo-btns"><button …>refresh</button>…</span>
//         <button class="voidwindo-close" title="close">×</button>
//       </div>
//       <div class="voidwindo-body">…</div>
//     </div>
//   </div>
//
//   attachVoidwindos(document);
//
// Positions persist per window id in localStorage; a closed window stays closed for the
// session (sessionStorage). Depends only on the .voidwindo styles in components.css
// and the tokens.

let zTop = 20;   // module-level: re-attaching must not restart the z counter

export function attachVoidwindos(root = document, { posKey = 'ludi.voidwindopos.', hiddenKey = 'ludi.voidwindohidden' } = {}) {
  const read = (store, key, fallback) => {
    try { const v = store.getItem(key); return v === null ? fallback : JSON.parse(v); }
    catch { return fallback; }
  };
  const write = (store, key, value) => {
    try { store.setItem(key, JSON.stringify(value)); }
    catch { /* storage full/blocked: windows just don't persist */ }
  };
  const hidden = () => read(sessionStorage, hiddenKey, []);
  for (const win of root.querySelectorAll('.voidwindo')) {
    if (hidden().includes(win.id)) win.style.display = 'none';
    if (!win.classList.contains('positioned')) {
      const p = win.id && read(localStorage, posKey + win.id, null);
      win.style.left = (p ? p.x : 12) + 'px';
      win.style.top = (p ? p.y : 12) + 'px';
      win.classList.add('positioned');
    }
    const title = win.querySelector('.voidwindo-title');
    if (title && !title.dataset.dragBound) {
      title.dataset.dragBound = '1';
      title.addEventListener('pointerdown', (event) => {
        if (event.target.closest('button')) return;  // buttons in the title stay clickable
        const rect = win.getBoundingClientRect();
        const ox = event.clientX - rect.left, oy = event.clientY - rect.top;
        win.style.zIndex = ++zTop;  // bring to front
        const move = (ev) => {
          if (!win.isConnected) return up();
          const x = Math.min(Math.max(ev.clientX - ox, 40 - rect.width), window.innerWidth - 40);
          const y = Math.min(Math.max(ev.clientY - oy, 0), window.innerHeight - 40);
          win.style.left = x + 'px';
          win.style.top = y + 'px';
        };
        const up = () => {
          document.removeEventListener('pointermove', move);
          document.removeEventListener('pointerup', up);
          document.removeEventListener('pointercancel', up);
          if (win.isConnected && win.id) write(localStorage, posKey + win.id, { x: parseFloat(win.style.left), y: parseFloat(win.style.top) });
        };
        document.addEventListener('pointermove', move);
        document.addEventListener('pointerup', up);
        document.addEventListener('pointercancel', up);
        event.preventDefault();
      });
    }
    const close = win.querySelector('.voidwindo-close');
    if (close && !close.dataset.bound) {
      close.dataset.bound = '1';
      close.addEventListener('click', () => {
        win.style.display = 'none';
        if (win.id) {
          const list = hidden();               // re-read: another attach call may have closed one since
          if (!list.includes(win.id)) {
            list.push(win.id);
            write(sessionStorage, hiddenKey, list);
          }
        }
      });
    }
  }
}
