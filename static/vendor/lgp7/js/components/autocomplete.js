// An auto-complete field: a text input backed by a native datalist (the browser renders and
// filters the suggestion dropdown — no JS list UI to maintain). createAutocomplete({ options, value,
// placeholder, onChange }) returns { el, input, value(), set(v), options }.
//   options: ['plain strings'] or [{ value, label }].

import { element } from '../dom.js';

let counter = 0;

export function createAutocomplete({ options = [], value = '', placeholder = '', onChange } = {}) {
  const listId = `ac-${++counter}`;
  const datalist = element('datalist', { id: listId },
    ...options.map((o) => {
      const v = typeof o === 'string' ? o : o.value;
      const label = typeof o === 'string' ? o : (o.label ?? o.value);
      return element('option', { value: v, text: label });
    }));
  const input = element('input', { class: 'field', type: 'text', list: listId, placeholder, autocomplete: 'off' });
  input.value = value;
  input.addEventListener('input', () => onChange?.(input.value));
  const el = element('span', { class: 'autocomplete' }, input, datalist);
  return { el, input, value: () => input.value, set(v) { input.value = v; }, options: datalist };
}
