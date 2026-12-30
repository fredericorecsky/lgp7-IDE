// Menus and pages.
//
// A section title's menu opens as a page over the content column (MenuPage, openMenuPage / attachMenu); an app
// page (openSheet) stacks on top of it; a right-click opens a small menu at the pointer (openMenuAt).
//
// Behaviours: a MenuPage closes on its back button (←) or Escape — a click outside leaves it open. An AppPage
// closes on back, outside click or Escape, revealing the menu underneath. A SelectionMenu closes on outside
// click or Escape. The item under the pointer or the focus is described beside the list. An entry with `toggle`
// flips in place and keeps the page open. Entries are read each time the menu opens, so check marks are current.
//
// Entries: { label, run, checked?, description?, page? } (page: content for an AppPage opened on top),
// { label, toggle: bool, run(on) } for a switch, or '-' for a separator.

import { element } from '../dom.js';

let openMenu = null;   // { title, panel, kind: 'page' | 'point' }
let pagePanel = null;  // an AppPage on top of a MenuPage

export function closeMenu() {
  if (!openMenu) return;
  openMenu.panel.remove();
  openMenu.title?.setAttribute('aria-expanded', 'false');
  openMenu = null;
}

export function closePage() {
  if (!pagePanel) return false;
  pagePanel.remove();
  pagePanel = null;
  return true;
}

// A switch (toggle) on its own — the same control a menu's toggle entries use: state in words ("on"/"off")
// beside a square track; on, the accent fills the track. createSwitch({ checked, label, onChange }).
export function createSwitch({ checked = false, label = '', onChange } = {}) {
  const text = element('span', { class: 'switch-text', text: checked ? 'on' : 'off' });
  const button = element('button', { type: 'button', class: 'switch', role: 'switch', 'aria-checked': String(checked) },
    text,
    element('span', { class: 'switch-track', 'aria-hidden': 'true' }, element('span', { class: 'switch-thumb' })),
    label ? element('span', { class: 'switch-label', text: label }) : null);
  const set = (on) => {
    button.setAttribute('aria-checked', String(on));
    text.textContent = on ? 'on' : 'off';
  };
  button.addEventListener('click', () => {
    const on = button.getAttribute('aria-checked') !== 'true';
    set(on);
    onChange?.(on);
  });
  return { el: button, checked: () => button.getAttribute('aria-checked') === 'true', set };
}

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

function itemButton(entry) {
  const { label, checked, run } = entry;
  const role = checked === undefined ? 'menuitem' : 'menuitemradio';
  const button = element('button', { type: 'button', class: 'menu-item', role },
    element('span', { class: 'check', text: checked ? '✓' : '' }),
    element('span', { text: label }));
  if (checked !== undefined) button.setAttribute('aria-checked', String(checked));
  button.addEventListener('click', (event) => {
    if (entry.page) {
      event.stopPropagation();  // opens a page on top; this click must not reach the document handler
      openSheet({ name: label, content: entry.page() });
    } else closeMenu();
    run?.();
  });
  return button;
}

function entryButton(entry) {
  return entry.toggle === undefined ? itemButton(entry) : toggleButton(entry);
}

function hostFor(host) {
  return host ?? document.querySelector('.main') ?? document.body;
}

// The page form of a menu: over the content column, headed by a back button and the title's name; the items on
// the left, the hovered or focused item's description on the right.
export function openMenuPage({ host, title, name, entries, subtitle = '' }) {
  closePage();
  closeMenu();
  const list = element('div', { class: 'menu-page-items', role: 'menu', 'aria-label': name });
  const about = element('p', { class: 'menu-page-about', 'aria-live': 'polite' });
  for (const entry of entries) {
    if (entry === '-') { list.append(element('hr')); continue; }
    const button = entryButton(entry);
    const describe = () => { about.textContent = entry.description ?? ''; };
    button.addEventListener('mouseenter', describe);
    button.addEventListener('focus', describe);
    list.append(button);
  }
  const back = element('button', { type: 'button', class: 'sheet-back', 'aria-label': 'Back', title: 'Back', text: '←' });
  back.addEventListener('click', (event) => {
    event.stopPropagation();
    closeMenu();
    title?.focus();
  });
  const panel = element('div', { class: 'menu-page' },
    element('header', { class: 'menu-page-header' }, back, element('h2', { class: 'menu-page-title', text: name })),
    subtitle ? element('p', { class: 'menu-page-subtitle', text: subtitle }) : '',
    element('div', { class: 'menu-page-body' }, list, about));
  hostFor(host).append(panel);
  title?.setAttribute('aria-expanded', 'true');
  openMenu = { title, panel, kind: 'page' };
  list.querySelector('button')?.focus();
  return panel;
}

// A menu at a point (a right-click): small, beside the pointer, closes on a click outside or Escape.
export function openMenuAt(x, y, entries) {
  closePage();
  closeMenu();
  const panel = element('div', { class: 'menu', role: 'menu' });
  for (const entry of entries) panel.append(entry === '-' ? element('hr') : entryButton(entry));
  document.body.append(panel);
  panel.style.left = `${Math.max(Math.min(x, window.innerWidth - panel.offsetWidth - 8), 8)}px`;
  panel.style.top = `${Math.max(Math.min(y, window.innerHeight - panel.offsetHeight - 8), 8)}px`;
  openMenu = { title: null, panel, kind: 'point' };
  panel.querySelector('button')?.focus();
  return panel;
}

// An sheet: over the content column, above the menu that opened it. Back button, outside click or Escape
// closes it back to the menu.
export function openSheet({ host, name, content }) {
  closePage();
  const back = element('button', { type: 'button', class: 'sheet-back', 'aria-label': 'Back', title: 'Back', text: '←' });
  back.addEventListener('click', (event) => { event.stopPropagation(); closePage(); });
  const panel = element('div', { class: 'sheet' },
    element('header', { class: 'sheet-header' }, back, element('h2', { class: 'menu-page-title sheet-title', text: name })),
    element('div', { class: 'sheet-content' }, content));
  hostFor(host).append(panel);
  pagePanel = panel;
  panel.querySelector('.sheet-back')?.focus();
  return panel;
}

// Attach a MenuPage to a section title: click opens it, Escape or the back button closes it.
// items: () => entries (read each time it opens); subtitle: () => a line under the page's name.
export function attachMenu(title, items, subtitle = () => '') {
  title.setAttribute('aria-haspopup', 'menu');
  title.setAttribute('aria-expanded', 'false');
  title.addEventListener('click', (event) => {
    event.stopPropagation();
    closePage();
    const wasMine = openMenu?.title === title;
    closeMenu();
    if (wasMine) return;
    const name = [...title.childNodes].find((node) => node.nodeType === Node.TEXT_NODE)?.textContent.trim() || title.textContent.trim();
    openMenuPage({ title, name, entries: items(), subtitle: subtitle() });
  });
}

document.addEventListener('click', (event) => {
  if (event.target.closest('.modal')) return;  // a dialog on top of a page is not a click "outside" it
  // composedPath, not contains: a handler may remove its own target mid-dispatch, and a detached target
  // would read as "outside" and close the page the click was inside of.
  const path = event.composedPath();
  if (pagePanel) {
    if (!path.includes(pagePanel)) closePage();  // back to the menu underneath
    return;
  }
  if (openMenu && openMenu.kind === 'point' && !path.includes(openMenu.panel)) closeMenu();
});
document.addEventListener('keydown', (event) => {
  if (event.key !== 'Escape') return;
  if (document.querySelector('.modal[open]')) return;  // an open dialog takes Escape first, and closes itself
  if (closePage()) return;  // the first Escape closes a page on top; the menu stays
  if (!openMenu) return;
  const { title } = openMenu;
  closeMenu();
  title?.focus();
});
