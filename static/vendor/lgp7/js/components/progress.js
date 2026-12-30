// A progress bar: a thin track with an accent fill. createProgress({ value, max }) — value null/undefined
// means indeterminate (a sliding segment). Returns { el, set(v), indeterminate(on), value() }.
// set(null) switches to indeterminate, set(number) to determinate.

import { element } from '../dom.js';

export function createProgress({ value = null, max = 100 } = {}) {
  const fill = element('div', { class: 'progress-fill' });
  const el = element('div', { class: 'progress', role: 'progressbar', 'aria-valuemin': '0', 'aria-valuemax': String(max) }, fill);
  const api = {
    el,
    value: () => (el.classList.contains('indeterminate') ? null : Number(el.getAttribute('aria-valuenow'))),
    set(v) {
      if (v === null || v === undefined) { api.indeterminate(true); return; }
      el.classList.remove('indeterminate');
      const pct = Math.max(0, Math.min(100, (v / max) * 100));
      fill.style.width = pct + '%';
      el.setAttribute('aria-valuenow', String(v));
    },
    indeterminate(on) {
      el.classList.toggle('indeterminate', on);
      if (on) { fill.style.width = ''; el.removeAttribute('aria-valuenow'); }
    },
  };
  api.set(value);
  return api;
}
