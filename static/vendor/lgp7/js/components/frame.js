// The frame: a side panel and a main column. The main column holds a tab bar over the views; with no tab open
// the views show the lobby (a pivot, the actions list, an info panel).
//
//   const frame = buildFrame(document.body, { sideSections: [{ title: 'worktree', content }] });
//   attachMenu(frame.sideSections[0].title, items);
//   const tabs = createTabs(frame.tabs, frame.views, frame.lobby);

import { element } from '../dom.js';

export function buildFrame(root, { sideSections = [] } = {}) {
  const side = element('aside', { class: 'side' });
  const sections = [];
  for (const s of sideSections) {
    const title = element('button', { type: 'button', class: 'title', text: s.title });
    const section = element('section', { class: 'block' + (s.grow ? ' grow' : '') },
      element('h2', { class: 'label' }, title), s.content ?? '');
    side.append(section);
    sections.push({ title, section });
  }

  const tabs = element('nav', { class: 'tabs', role: 'tablist' });
  const views = element('div', { class: 'views' });
  const pivot = element('p', { class: 'mode-pivot', 'aria-label': 'View' });
  const actions = element('div', { class: 'actions' });
  const hint = element('p', { class: 'muted', text: 'or pick an item on the left.' });
  const info = element('aside', { class: 'info-panel', hidden: '' });
  const lobby = element('div', { class: 'lobby' },
    element('div', { class: 'lobby-main' }, pivot, actions, hint), info);
  views.append(lobby);
  const main = element('main', { class: 'main' },
    element('div', { class: 'tabbar' }, tabs), views);

  root.append(side, main);
  return { side, main, tabs, views, lobby, pivot, actions, info, sideSections: sections };
}
