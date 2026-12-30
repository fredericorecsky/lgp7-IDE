// A check box: a native input in a label, square Metro mark, the checked one filled with the
// accent, an optional indeterminate dash. createCheckbox({ label, checked, indeterminate, onChange })
// returns { el, checked(), set(v), indeterminate(v), input }.

import { element } from '../dom.js';

export function createCheckbox({ label = '', checked = false, indeterminate = false, onChange } = {}) {
  const input = element('input', { type: 'checkbox' });
  input.checked = checked;
  input.indeterminate = indeterminate;
  input.addEventListener('change', () => onChange?.(input.checked));
  const el = element('label', { class: 'checkbox' },
    input,
    element('span', { class: 'checkbox-mark', 'aria-hidden': 'true' }),
    element('span', { class: 'checkbox-text', text: label }));
  return {
    el,
    input,
    checked: () => input.checked,
    set(v) { input.checked = v; input.indeterminate = false; },
    indeterminate(v) { input.indeterminate = v; },
  };
}
