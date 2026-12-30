// A radio group: native inputs in a fieldset (arrow keys move natively), square Metro marks, the checked
// one filled with the accent. createRadioGroup({ name, options: [{ value, label }], value, onChange })
// returns { el, value(), set(value), radios }.

import { element } from '../dom.js';

export function createRadioGroup({ name, options = [], value = null, onChange } = {}) {
  const fieldset = element('fieldset', { class: 'radio-group', role: 'radiogroup' });
  const radios = new Map();
  for (const opt of options) {
    const id = `${name}-${opt.value}`;
    const input = element('input', { type: 'radio', id, name, value: opt.value });
    if (opt.value === value) input.checked = true;
    input.addEventListener('change', () => { if (input.checked) onChange?.(input.value); });
    fieldset.append(element('label', { class: 'radio', for: id },
      input,
      element('span', { class: 'radio-mark', 'aria-hidden': 'true' }),
      element('span', { class: 'radio-text', text: opt.label })));
    radios.set(opt.value, input);
  }
  return {
    el: fieldset,
    value: () => fieldset.querySelector('input:checked')?.value ?? null,
    set(v) { const r = radios.get(v); if (r) r.checked = true; },
    radios,
  };
}
