// Appearance: the page's skin, the editor's colour theme for light and for dark mode (the page follows the OS), the fonts.
// The server keeps the values in the settings ([appearance], written to settings.user.toml) and lists the choices.
// Every editor registers here; a change of value or of OS mode applies to the open ones at once.

import { getAppearance, setAppearance } from './api.js';
import { element } from './dom.js';

const LABELS = {
  skin: 'Skin',
  mode: 'Light or dark',
  notifications: 'Notifications',
  files_notice: 'Files view notification',
  preview_side: 'Preview side (split view)',
  theme_light: 'Editor theme, light mode',
  theme_dark: 'Editor theme, dark mode',
  code_font: 'Code font',
  code_font_size: 'Code font size',
  panel_font: 'Left panel font',
  panel_font_size: 'Left panel font size',
};

// A font choice as CSS: a named font with the monospace stack behind it, or the interface's own (Selawik is it).
const fontStack = (name) => (name === 'System UI' || name === 'Selawik' ? 'var(--sans)' : `"${name}", var(--mono)`);

const darkQuery = window.matchMedia('(prefers-color-scheme: dark)');
const editors = new Set();
let values = { skin: 'ludicrous', mode: 'auto', theme_light: 'ludicrous-light', theme_dark: 'ludicrous' };
let choices = {};
let labels = {};

// Dark when the setting says so, or when it follows the OS and the OS is dark.
const isDark = () => (values.mode === 'auto' || !values.mode ? darkQuery.matches : values.mode === 'dark');

// The mode on <html data-mode> (the CSS reads it), remembered in this browser so the next load starts in it.
function applyMode() {
  document.documentElement.dataset.mode = isDark() ? 'dark' : 'light';
  try { localStorage.setItem('mode', values.mode || 'auto'); } catch { /* the setting stays the source */ }
}
try { values.mode = localStorage.getItem('mode') || 'auto'; } catch { /* auto */ }
applyMode();

// Whether the notification bar shows (Appearance → Notifications).
export const notificationsOn = () => values.notifications !== 'off';
// Whether switching the files view says so (Files menu toggle, or Appearance).
export const filesNoticeOn = () => values.files_notice !== 'off';
// Whether a changed file's tab also cycles to the file's info view (Worktree → Behaviours); off until the
// setting says on.
export const diffInfoOn = () => values.diff_info === 'on';
// Set one value from another page (Worktree → Behaviours); the getters and the open editors follow at once.
export async function setAppearanceKey(key, value) {
  ({ values } = await setAppearance({ [key]: value }));
  apply();
  return values[key];
}
export async function setFilesNotice(on) {
  ({ values } = await setAppearance({ files_notice: on ? 'on' : 'off' }));
}

// Which side of the editor a preview shows on in the split view (Appearance → Preview side); the CSS reads it
// from <html data-preview-side>.
export const previewSide = () => values.preview_side || 'right';

export const currentTheme = () => (isDark() ? values.theme_dark : values.theme_light);

// Font on :root (the CSS reads it), theme on the open editors; closed editors are dropped.
function apply() {
  applyMode();
  if (!values.skin || values.skin === 'none') delete document.documentElement.dataset.skin;
  else document.documentElement.dataset.skin = values.skin;
  document.documentElement.dataset.previewSide = previewSide();
  const root = document.documentElement.style;
  if (values.code_font) root.setProperty('--code-font', fontStack(values.code_font));
  if (values.code_font_size) root.setProperty('--code-font-size', `${values.code_font_size}px`);
  if (values.panel_font) root.setProperty('--panel-font', fontStack(values.panel_font));
  if (values.panel_font_size) root.setProperty('--panel-font-size', `${values.panel_font_size}px`);
  for (const editor of editors) {
    if (!editor.getWrapperElement().isConnected) {
      editors.delete(editor);
      continue;
    }
    editor.setOption('theme', currentTheme());
    editor.refresh();
  }
}

export function register(editor) {
  editors.add(editor);
}

// Before the first editor opens; the defaults above stand in when the server cannot answer.
export async function loadAppearance() {
  try {
    ({ values, choices, labels } = await getAppearance());
  } catch {
    return;
  }
  apply();
}

darkQuery.addEventListener('change', apply);

function picker(key) {
  const select = element('select', { 'aria-label': LABELS[key] });
  select.append(...choices[key].map((choice) => new Option(labels[choice] ?? String(choice), String(choice))));
  select.value = String(values[key]);
  select.addEventListener('change', async () => {
    const value = typeof choices[key][0] === 'number' ? Number(select.value) : select.value;
    try {
      ({ values } = await setAppearance({ [key]: value }));
    } catch {
      select.value = String(values[key]);
      return;
    }
    apply();
  });
  return element('label', { class: 'appearance-row' }, element('span', { text: LABELS[key] }), select);
}

// Worktree → Appearance, a page in a tab: one row per choice, each change saved and applied at once.
export async function appearanceRows() {
  await loadAppearance();
  return Object.keys(LABELS).filter((key) => choices[key]).map(picker);
}
