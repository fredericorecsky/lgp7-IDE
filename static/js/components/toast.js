// A notification bar across the top of the page, gone after a few seconds: what a keyboard shortcut did (which
// nothing on screen may show), what a plugin says (api.notify). One at a time; a new one replaces the current one.
// Not shown when Appearance → Notifications is off.

import { notificationsOn } from '../appearance.js';
import { element } from '../dom.js';

const SHOWN_MS = 2500;
let bar = null;
let timer = null;

export function toast(title, text = '') {
  if (!notificationsOn()) return;
  if (!bar) {
    bar = element('div', { class: 'toast', role: 'status', 'aria-live': 'polite' });
    document.body.append(bar);
  }
  bar.replaceChildren(element('strong', { text: title }), text ? element('span', { text }) : '');
  bar.classList.add('shown');
  clearTimeout(timer);
  timer = setTimeout(() => bar.classList.remove('shown'), SHOWN_MS);
}
