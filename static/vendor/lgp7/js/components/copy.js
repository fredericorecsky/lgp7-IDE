// Copy buttons: [data-copy="#sel"] copies the value (input) or text (any element) of the
// selected element to the clipboard, and the button says "copied" for a moment. If the
// attribute is not a selector (or matches nothing), the attribute value itself is copied.
//   <input id="token" …><button type="button" data-copy="#token">copy</button>
//   <button type="button" data-copy="literal text">copy</button>
// Delegate once per root; re-call after DOM swaps if the root itself is replaced.

import { copyText } from './codeblock.js';

export function attachCopyButtons(root = document) {
  const holder = root.dataset ? root : document.documentElement;
  if (holder.dataset.copyBound) return;
  holder.dataset.copyBound = '1';
  root.addEventListener('click', async (evt) => {
    const b = evt.target && evt.target.closest && evt.target.closest('[data-copy]');
    if (!b) return;
    const attr = b.getAttribute('data-copy');
    let text = null;
    try {
      const src = document.querySelector(attr);
      if (src) text = src.value !== undefined ? src.value : src.textContent;
    } catch { /* not a selector — copy the attribute literally */ }
    if (text === null) text = attr;
    let ok = false;
    try {
      ok = await copyText(text);
    } catch { return; }
    if (!ok) return;                       // clipboard refused — leave the label alone
    if (b.dataset.copied) return;          // already showing "copied" — don't re-arm
    const old = b.textContent;
    b.dataset.copied = '1';
    b.textContent = 'copied';
    setTimeout(() => { delete b.dataset.copied; b.textContent = old; }, 1200);
  });
}
