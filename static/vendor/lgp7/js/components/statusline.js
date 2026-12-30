// The statusline: a one-unit bar pinned to the bottom of the page (vim/tmux status line; WP7's
// closest things were the system tray on top and the chunky application bar). One line of plain
// text in the UI font; when there is multiline detail, a triangle on the left expands a panel above
// the bar (mono font, plain text only — never formatted). Colors come from tokens, so they follow
// light/dark mode: kind 'info' (default) shows in the accent — for something special — 'error' in
// danger, 'plain' in the normal foreground.
//
//   const bar = attachStatusline();            // idempotent — one per page
//   bar.set('PASS 14/14 — components');     // one line, accent
//   bar.set('FAIL 1/14', { kind: 'error', detail: 'pass …\nFAIL …\n…' });
//   bar.clear();
//   bar.el                                    // the bar element

import { element } from '../dom.js';

export function attachStatusline(root = document.body) {
  const existing = root.querySelector(':scope > .statusline');
  if (existing && existing._api) return existing._api;

  const toggle = element('button', { type: 'button', class: 'statusline-toggle', text: '▸', title: 'expand', 'aria-expanded': 'false', 'aria-label': 'expand details', style: 'display:none' });
  const text = element('span', { class: 'statusline-text' });
  const panel = element('div', { class: 'statusline-panel', hidden: '' });
  const bar = element('div', { class: 'statusline info', role: 'status' }, toggle, text, panel);
  root.append(bar);

  toggle.addEventListener('click', () => {
    const open = panel.hidden;
    panel.hidden = !open;
    toggle.textContent = open ? '▾' : '▸';
    toggle.setAttribute('aria-expanded', String(open));
    toggle.title = open ? 'collapse' : 'expand';
  });

  const api = {
    el: bar,
    set(line, { kind = 'info', detail = '' } = {}) {
      text.textContent = line;                        // plain text only, never markup
      bar.className = 'statusline ' + kind;
      panel.textContent = detail;
      const multiline = typeof detail === 'string' && detail.includes('\n');
      toggle.style.display = multiline ? '' : 'none';  // the triangle appears only for multiline detail
      if (!multiline) { panel.hidden = true; toggle.textContent = '▸'; toggle.setAttribute('aria-expanded', 'false'); }
    },
    clear() { api.set(''); },
    toggle,
  };
  bar._api = api;
  return api;
}
