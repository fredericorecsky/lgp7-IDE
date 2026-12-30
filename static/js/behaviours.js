// Worktree → Settings → behaviours: the switches that change how the editor acts, plus the headless agent's
// permission mode as a dropdown. The switches are on/off keys of the settings' [appearance] table, read from and
// written to settings.user.toml by the server, so the page shows what the file says and a flip is kept there; the
// getters (diffInfoOn, …) follow at once. The permission mode is a root setting (agent_permission) with the same
// live-write route through /api/agent-settings.

import { element } from '/static/vendor/lgp7/js/index.js';
import { getAppearance, getAgentSettings, setAgentSettings } from './api.js';
import { setAppearanceKey } from './appearance.js';

// The behaviours, in the order the page lists them.
const BEHAVIOURS = [
  {
    key: 'diff_info',
    label: 'File info on changed-file tabs',
    hint: 'A changed file’s tab cycles diff, editor, blame, and then the file info with its notes. Off, the cycle stops at the blame.',
  },
  {
    key: 'agent_mcp',
    label: 'Send the editor MCP server to agent CLI runs',
    hint: 'On, each headless claude run is given only the lgp7-ide MCP server (its token by environment reference, never in a file). Vibe has no per-run MCP flag — it uses its own config either way.',
  },
];

// The headless agent's permission mode, as a dropdown next to the switches: what a run may do without asking.
const PERMISSION_HINT = 'What a headless agent CLI run may do without asking: edits (read-only tools, file edits and the editor MCP auto-accepted), ask (every other tool call, bash included, shows a yes/no modal in the editor page — claude only; a headless vibe run has no approval UI, so there ask denies), all (auto-approve everything).';

function permissionRow(current, choices) {
  const select = element('select', { 'aria-label': 'Headless agent permission' });
  select.append(...choices.map((choice) => new Option(choice, choice)));
  select.value = current;
  select.addEventListener('change', async () => {
    const value = select.value;
    select.disabled = true;
    try {
      const answer = await setAgentSettings({ agent_permission: value });
      select.value = answer.agent_permission;
    } catch {
      select.value = current;  // refused: show what the settings still say
    }
    select.disabled = false;
  });
  return element('div', { class: 'behaviour-row' },
    element('div', {}, element('span', { class: 'behaviour-label', text: 'Headless agent permission' }),
      element('p', { class: 'muted behaviour-hint', text: PERMISSION_HINT })),
    select);
}

// One row per behaviour: the label with its hint, and the on/off switch. A click flips the value in the settings
// and re-reads the answer, so what shows is what the file now says. The agent permission dropdown follows them.
export async function behavioursRows() {
  let values;
  try {
    ({ values } = await getAppearance());
  } catch (error) {
    return [element('p', { class: 'muted', text: `Could not read the settings: ${error.message}` })];
  }
  const rows = BEHAVIOURS.map(({ key, label, hint }) => {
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
  try {
    const settings = await getAgentSettings();
    rows.push(permissionRow(settings.agent_permission, settings.permissions));
  } catch {
    // the agent endpoints are off (agent_enabled = false): no dropdown
  }
  return rows;
}
