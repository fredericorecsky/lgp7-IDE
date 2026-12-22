// Worktree → Behaviours: the switches that change how the editor acts. Each one is an on/off key of the
// settings' [appearance] table, read from and written to settings.user.toml by the server, so the page shows
// what the file says and a flip is kept there; the getters (diffInfoOn, …) follow at once.

import { element } from './dom.js';
import { getAppearance } from './api.js';
import { setAppearanceKey } from './appearance.js';

// The behaviours, in the order the page lists them.
const BEHAVIOURS = [
  {
    key: 'diff_info',
    label: 'File info on changed-file tabs',
    hint: 'A changed file’s tab cycles diff, editor, blame, and then the file info with its notes. Off, the cycle stops at the blame.',
  },
];

// One row per behaviour: the label with its hint, and the on/off switch. A click flips the value in the settings
// and re-reads the answer, so what shows is what the file now says.
export async function behavioursRows() {
  let values;
  try {
    ({ values } = await getAppearance());
  } catch (error) {
    return [element('p', { class: 'muted', text: `Could not read the settings: ${error.message}` })];
  }
  return BEHAVIOURS.map(({ key, label, hint }) => {
    const text = element('span', { class: 'switch-text', text: values[key] === 'on' ? 'on' : 'off' });
    const button = element('button', { type: 'button', class: 'switch', role: 'switch',
      'aria-checked': String(values[key] === 'on'), 'aria-label': label },
      element('span', { class: 'switch-track', 'aria-hidden': 'true' }, element('span', { class: 'switch-thumb' })), text);
    button.addEventListener('click', async () => {
      button.disabled = true;
      try {
        values[key] = await setAppearanceKey(key, values[key] === 'on' ? 'off' : 'on');
      } catch {
        button.disabled = false;
        return;
      }
      button.disabled = false;
      button.setAttribute('aria-checked', String(values[key] === 'on'));
      text.textContent = values[key] === 'on' ? 'on' : 'off';
    });
    return element('div', { class: 'behaviour-row' },
      element('div', {}, element('span', { class: 'behaviour-label', text: label }), element('p', { class: 'muted behaviour-hint', text: hint })),
      button);
  });
}
