// A notification bar across the top of the page, gone after a few seconds: what a shortcut did (which nothing
// on screen may show), or what anything else wants the user to see now. One at a time; a new one replaces the
// current one. It takes the page's colours inverted, so it stands out without a new colour.
//
// Two ways to fire one — pick per call site:
//   toast('saved', 'ledger entry 12 added');                      // from JS that imports ludi
//   dispatchEvent(new CustomEvent('ludi:toast', {                 // from anywhere: inline script,
//     detail: { title: 'saved', text: '…', ms: 2500 } }));        // htmx hx-on, server-pushed events, …
// A string detail works too: detail: 'saved'. toast() returns a handle with dismiss().

import { element } from '../dom.js';

const SHOWN_MS = 2500;
let enabled = true;
let bar = null;
let timer = null;

export function setNotificationsOn(on) { enabled = on; }

export function toast(title, text = '', shownMs = SHOWN_MS) {
  if (!enabled) return null;
  if (!bar) {
    bar = element('div', { class: 'toast', role: 'status', 'aria-live': 'polite' });
    document.body.append(bar);
  }
  bar.replaceChildren(element('strong', { text: title }), text ? element('span', { text }) : '');
  bar.classList.add('shown');
  clearTimeout(timer);
  timer = setTimeout(() => bar.classList.remove('shown'), shownMs);
  return { dismiss() { clearTimeout(timer); bar.classList.remove('shown'); } };
}

// Event bridge, installed once per page: the app never needs to import ludi to say something.
window.addEventListener('ludi:toast', (e) => {
  const d = e.detail;
  if (typeof d === 'string') toast(d);
  else if (d && typeof d === 'object') toast(d.title ?? '', d.text ?? '', d.ms);
});

