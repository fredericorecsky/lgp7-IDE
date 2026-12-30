// A slider: a native input[type=range] themed to the tokens (thin track, square accent thumb,
// accent fill up to the value via --fill). createSlider({ min, max, step, value, label, onChange })
// returns { el, input, value(), set(v) }.

import { element } from '../dom.js';

export function createSlider({ min = 0, max = 100, step = 1, value = null, label = '', onChange } = {}) {
  const attrs = { class: 'slider', type: 'range', min: String(min), max: String(max), step: String(step) };
  if (label) attrs['aria-label'] = label;
  const input = element('input', attrs);
  const setFill = () => {
    const pct = ((input.value - min) / (max - min)) * 100;
    input.style.setProperty('--fill', pct + '%');
  };
  input.value = String(value ?? min);
  setFill();
  input.addEventListener('input', () => { setFill(); onChange?.(Number(input.value)); });
  const el = label
    ? element('label', { class: 'slider-row' }, element('span', { class: 'muted', text: label }), input)
    : input;
  return { el, input, value: () => Number(input.value), set(v) { input.value = String(v); setFill(); } };
}
