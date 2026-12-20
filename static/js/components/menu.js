// A section title's menu opens as a page over the right column (its name as the heading, the items as a list, and
// beside them the description of the item under the pointer or the focus); a menu at a point (a right-click) stays
// small, beside the pointer. An entry with `toggle` (true or false) is a switch: it stays open and flips in place. The items are read each time it opens, so a
// check mark always shows the current choice. A choice, a click outside the items or Escape closes it.

import { element } from '../dom.js';

let openMenu = null;

function close() {
  if (!openMenu) return;
  openMenu.panel.remove();
  openMenu.title?.setAttribute('aria-expanded', 'false');
  openMenu = null;
}

// A switch entry: its state said in words beside the track; a click flips it and keeps the page open.
function toggleButton(entry) {
  let on = entry.toggle;
  const text = element('span', { class: 'switch-text', text: on ? 'on' : 'off' });
  const button = element('button', { type: 'button', class: 'menu-item menu-toggle switch', role: 'menuitemcheckbox', 'aria-checked': String(on) },
    element('span', { class: 'switch-track', 'aria-hidden': 'true' }, element('span', { class: 'switch-thumb' })), text,
    element('span', { class: 'menu-toggle-label', text: entry.label }));
  button.addEventListener('click', async (event) => {
    event.stopPropagation();
    on = !on;
    button.setAttribute('aria-checked', String(on));
    text.textContent = on ? 'on' : 'off';
    await entry.run(on);
  });
  return button;
}

function itemButton({ label, checked, run }) {
  const role = checked === undefined ? 'menuitem' : 'menuitemradio';
  const button = element(
    'button',
    { type: 'button', class: 'menu-item', role },
    element('span', { class: 'check', text: checked ? '✓' : '' }),
    element('span', { text: label }),
  );
  if (checked !== undefined) button.setAttribute('aria-checked', String(checked));
  button.addEventListener('click', () => {
    close();
    run();
  });
  return button;
}

// The page form: over the right column, headed by the title's own name (its first text, without counts).
function openPage(title, entries, subtitle = '') {
  const name = [...title.childNodes].find((node) => node.nodeType === Node.TEXT_NODE)?.textContent.trim() || title.textContent.trim();
  const list = element('div', { class: 'menu-page-items', role: 'menu', 'aria-label': name });
  const about = element('p', { class: 'menu-page-about', 'aria-live': 'polite' });
  for (const entry of entries) {
    if (entry === '-') {
      list.append(element('hr'));
      continue;
    }
    const button = entry.toggle === undefined ? itemButton(entry) : toggleButton(entry);
    const describe = () => {
      about.textContent = entry.description ?? '';
    };
    button.addEventListener('mouseenter', describe);
    button.addEventListener('focus', describe);
    list.append(button);
  }
  const panel = element('div', { class: 'menu-page' }, element('h2', { class: 'menu-page-title', text: name }),
    subtitle ? element('p', { class: 'menu-page-subtitle', text: subtitle }) : '',
    element('div', { class: 'menu-page-body' }, list, about));
  panel.addEventListener('click', (event) => {
    if (!list.contains(event.target) || event.target === list) close();
  });
  (document.querySelector('.main') ?? document.body).append(panel);
  title.setAttribute('aria-expanded', 'true');
  openMenu = { title, panel };
  list.querySelector('button')?.focus();
}

// title: the element it belongs to (null for a menu at a point); x, y: its top left corner.
function open(title, entries, x, y, subtitle) {
  if (title) {
    openPage(title, entries, subtitle);
    return;
  }
  const panel = element('div', { class: 'menu', role: 'menu' });
  for (const entry of entries) panel.append(entry === '-' ? element('hr') : itemButton(entry));
  document.body.append(panel);
  panel.style.left = `${Math.max(Math.min(x, window.innerWidth - panel.offsetWidth - 8), 8)}px`;
  panel.style.top = `${Math.max(Math.min(y, window.innerHeight - panel.offsetHeight - 8), 8)}px`;
  title?.setAttribute('aria-expanded', 'true');
  openMenu = { title, panel };
  panel.querySelector('button')?.focus();
}

export function openMenuAt(x, y, entries) {
  close();
  open(null, entries, x, y);
}

// subtitle: an optional function answering a line shown under the menu page's name (read each time it opens).
export function attachMenu(title, items, subtitle = () => '') {
  title.setAttribute('aria-haspopup', 'menu');
  title.setAttribute('aria-expanded', 'false');
  title.addEventListener('click', (event) => {
    event.stopPropagation();
    const wasMine = openMenu?.title === title;
    close();
    if (wasMine) return;
    open(title, items(), 0, 0, subtitle());
  });
}

document.addEventListener('click', (event) => {
  if (openMenu && !openMenu.panel.contains(event.target)) close();
});
document.addEventListener('keydown', (event) => {
  if (event.key !== 'Escape' || !openMenu) return;
  const { title } = openMenu;
  close();
  title?.focus();
});
