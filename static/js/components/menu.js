// A section title's menu opens as a page over the right column (its name as the heading with a back button, the
// items as a list, and beside them the description of the item under the pointer or the focus); a menu at a point
// (a right-click) stays small, beside the pointer. An entry with `toggle` (true or false) is a switch: it stays
// open and flips in place. The items are read each time it opens, so a check mark always shows the current choice.
// A choice or Escape closes a page menu; its back button (←) closes it too — a click outside does not.

import { element } from '../dom.js';

let openMenu = null;

function close() {
  if (!openMenu) return;
  openMenu.panel.remove();
  openMenu.title?.setAttribute('aria-expanded', 'false');
  openMenu = null;
}

// An app page (Plugins, Appearance, …) can sit on top of a menu page: while one is open, a click outside it
// closes the page and reveals the menu again; Escape does the same before the menu itself closes (its own back
// button or Escape closes the menu).
let pagePanel = null;
export function setPagePanel(panel) { pagePanel = panel; }
export function closePage() {
  if (!pagePanel) return false;
  pagePanel.remove();
  pagePanel = null;
  return true;
}
export { close as closeMenu };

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

function itemButton(entry) {
  const { label, checked, run } = entry;
  const role = checked === undefined ? 'menuitem' : 'menuitemradio';
  const button = element(
    'button',
    { type: 'button', class: 'menu-item', role },
    element('span', { class: 'check', text: checked ? '✓' : '' }),
    element('span', { text: label }),
  );
  if (checked !== undefined) button.setAttribute('aria-checked', String(checked));
  button.addEventListener('click', (event) => {
    if (entry.page) event.stopPropagation();  // opens a page on top; this click must not reach the document
    // handler after the page is set, or it would close the page again right away
    else close();
    run();
  });
  return button;
}

// The page form: over the right column, headed by a back button and the title's own name (its first text, without
// counts); the back button (or Escape) closes it — a click outside leaves it open.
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
  const back = element('button', { type: 'button', class: 'app-page-back', 'aria-label': 'Back', title: 'Back to the action screen', text: '←' });
  back.addEventListener('click', (event) => {
    event.stopPropagation();
    close();
    title.focus();
  });
  const panel = element('div', { class: 'menu-page' }, element('header', { class: 'menu-page-header' }, back, element('h2', { class: 'menu-page-title', text: name })),
    subtitle ? element('p', { class: 'menu-page-subtitle', text: subtitle }) : '',
    element('div', { class: 'menu-page-body' }, list, about));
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
    closePage();
    const wasMine = openMenu?.title === title;
    close();
    if (wasMine) return;
    open(title, items(), 0, 0, subtitle());
  });
}

document.addEventListener('click', (event) => {
  if (event.target.closest('.modal')) return;  // a dialog on top of a page is not a click "outside" it
  // composedPath, not contains: a handler may remove its own target mid-dispatch (a re-render), and the
  // detached target would read as "outside" and close the page the click was inside of.
  const path = event.composedPath();
  if (pagePanel) {
    if (!path.includes(pagePanel)) closePage();  // back to the menu underneath
    return;
  }
  // A page menu (a section title's) stays open on a click outside — its back button or Escape closes it. Only a
  // menu at a point (a right-click) closes on a click outside.
  if (openMenu && !openMenu.title && !path.includes(openMenu.panel)) close();
});
document.addEventListener('keydown', (event) => {
  if (event.key !== 'Escape') return;
  if (document.querySelector('.modal[open]')) return;  // an open dialog takes Escape first, and closes itself
  if (closePage()) return;  // the first Escape closes a page on top; the menu stays
  if (!openMenu) return;
  const { title } = openMenu;
  close();
  title?.focus();
});
