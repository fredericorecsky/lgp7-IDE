// Appearance: the editor's colour theme for light and for dark mode (the page follows the OS), the fonts.
// The page's look is the LGP7 design (vendored lgp7.css), always on. The server keeps the values in the settings
// ([appearance], written to settings.user.toml) and lists the choices.
// Every editor registers here; a change of value or of OS mode applies to the open ones at once.

import { getAppearance, setAppearance } from './api.js';
import { element, setNotificationsOn } from '/static/vendor/lgp7/js/index.js';

const LABELS = {
  mode: 'Light or dark',
  accent: 'Accent colour',
  notifications: 'Notifications',
  files_notice: 'Files view notification',
  preview_side: 'Preview side (split view)',
  theme_light: 'Editor theme, light mode',
  theme_dark: 'Editor theme, dark mode',
  code_font: 'Code font',
  code_font_size: 'Code font size',
  panel_font: 'Left panel font',
  panel_font_size: 'Left panel font size',
  window_scale: 'Window scale (Linux app window)',
};

// A font choice as CSS: a named font with the monospace stack behind it, or the interface's own (Selawik is it).
const fontStack = (name) => (name === 'System UI' || name === 'Selawik' ? 'var(--sans)' : `"${name}", var(--mono)`);

// The accent choices as CSS: the Windows Phone 7 accent palette, [accent, on-accent]. The light accents (blue,
// lime) keep the dark on-accent the design uses; the rest take white.
const ACCENT_COLORS = {
  blue: ['#1ba1e2', '#04222e'],
  brown: ['#a05000', '#ffffff'],
  green: ['#339933', '#ffffff'],
  lime: ['#a2c139', '#04222e'],
  magenta: ['#d80073', '#ffffff'],
  orange: ['#f09609', '#04222e'],
  pink: ['#ff0097', '#ffffff'],
  purple: ['#a200ff', '#ffffff'],
  red: ['#e51400', '#ffffff'],
  teal: ['#00aba9', '#ffffff'],
};

const darkQuery = window.matchMedia('(prefers-color-scheme: dark)');
const editors = new Set();
let values = { mode: 'auto', accent: 'blue', diff_info: 'on', theme_light: 'ludicrous-light', theme_dark: 'ludicrous' };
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

// Whether switching the files view says so (Files menu toggle, or Appearance).
export const filesNoticeOn = () => values.files_notice !== 'off';
// Whether a changed file's tab also cycles to the file's info view (Worktree → Settings → behaviours); off until the
// setting says on.
export const diffInfoOn = () => values.diff_info === 'on';
// Set one value from another page (Worktree → Settings → behaviours); the getters and the open editors follow at once.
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
  setNotificationsOn(values.notifications !== 'off');
  document.documentElement.dataset.previewSide = previewSide();
  const root = document.documentElement.style;
  const accent = ACCENT_COLORS[values.accent] ?? ACCENT_COLORS.blue;
  root.setProperty('--accent', accent[0]);
  root.setProperty('--on-accent', accent[1]);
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

// Worktree → Settings → appearance, one section of the page: one row per choice, each change saved and applied
// at once.
export async function appearanceRows() {
  await loadAppearance();
  return Object.keys(LABELS).filter((key) => choices[key]).map(picker);
}
