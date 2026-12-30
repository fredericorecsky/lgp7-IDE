// A pivot: a row of text choices (the files view, a documents row); the current one stands out. Keyboard: the
// choices are buttons (Enter/Space). onChange(value) fires only when the choice actually changes.
// An option may carry href (e.g. '#section-id') — then it renders as an anchor, so the choice also
// navigates (that is what drives .doc-tabs switching in pure CSS).

import { element } from '../dom.js';

// options: [{ value, label, href? }]
export function createPivot(container, options, onChange) {
  const spans = new Map();
  let current = null;
  for (const opt of options) {
    const span = opt.href
      ? element('a', { 'data-view': opt.value, role: 'tab', href: opt.href, text: opt.label })
      : element('span', { 'data-view': opt.value, role: 'button', tabindex: '0', text: opt.label });
    const choose = () => { if (span.dataset.view !== current) select(span.dataset.view); };
    span.addEventListener('click', choose);
    span.addEventListener('keydown', (event) => {
      if ((event.key === 'Enter' || event.key === ' ') && span.dataset.view !== current) {
        event.preventDefault();
        select(span.dataset.view);
      }
    });
    spans.set(opt.value, span);
    container.append(span);
  }
  function select(value) {
    current = value;
    for (const [v, span] of spans) {
      span.classList.toggle('current', v === value);
      if (v === value) span.setAttribute('aria-current', 'true');
      else span.removeAttribute('aria-current');
    }
    onChange?.(value);
  }
  if (options.length) select(options[0].value);
  return { select, value: () => current, spans };
}
