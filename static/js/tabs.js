// The open tabs. A tab is {id, title, kindLabel, element, isDirty(), save(), onShow()}; closing a dirty one asks.
// A tab with unsaved changes has a blue frame, on its header and around its view.
// A tab may add beforeClose(): run only when its close button is clicked, false keeps the tab open, 'discard'
// closes it without asking about unsaved changes.
// A tab may add cycle(): run when its header is clicked while active, answering (or resolving to) the new kind label.
// A tab may add reload(): app.js runs it when the page gets the focus back.
// A tab may add onClose(): run whenever the tab closes, by its × or by switching worktree (a terminal tab only
// detaches there; its shell is killed from the Terminals page).
// onClosedByUser runs after a close button closed its tab (not when switching worktree closes them all).

import { ask } from './components/modal.js';
import { element } from './dom.js';

export function createTabs(bar, views, empty, { onChange, onClosedByUser }) {
  const tabs = new Map();
  let activeId = null;

  // What the × does (also a shortcut): beforeClose, then close, asking about unsaved changes unless discarded.
  async function requestClose(tab) {
    const verdict = tab.beforeClose ? await tab.beforeClose() : true;
    if (!verdict) return;
    if (await closeTab(tab.id, { askFirst: verdict !== 'discard' })) onClosedByUser();
  }

  // What a click on the active tab does (also a shortcut): its next view, and the label for it.
  async function cycle(tab) {
    if (!tab.cycle) return;
    tab.header.querySelector('.kind').textContent = await tab.cycle();
  }

  function headerFor(tab) {
    const close = element('button', { class: 'close', type: 'button', title: 'Close', 'aria-label': `Close ${tab.title}`, text: '×' });
    close.addEventListener('click', (event) => {
      event.stopPropagation();
      requestClose(tab);
    });
    // The close button first: with many tabs open it stays where the eye starts.
    const header = element(
      'div',
      { class: 'tab', role: 'tab', tabindex: '0', title: tab.id },
      close,
      element('span', { class: 'kind', text: tab.kindLabel }),
      element('span', { class: 'title', text: tab.title }),
    );
    const choose = () => (tab.id === activeId ? cycle(tab) : activate(tab.id));
    header.addEventListener('click', choose);
    header.addEventListener('keydown', (event) => event.key === 'Enter' && choose());
    return header;
  }

  function activate(id) {
    activeId = id;
    for (const tab of tabs.values()) {
      const active = tab.id === id;
      tab.header.classList.toggle('active', active);
      tab.element.hidden = !active;
      if (active) tab.onShow();
    }
    empty.hidden = tabs.size > 0;
    onChange();
  }

  async function closeTab(id, { askFirst = true } = {}) {
    const tab = tabs.get(id);
    if (askFirst && tab.isDirty()) {
      const answer = await ask(`Save your changes to ${tab.title}?`, [
        { label: 'Cancel', value: 'cancel' },
        { label: "Don't save", value: 'discard' },
        { label: 'Save', value: 'save' },
      ]);
      if (answer === 'cancel') return false;
      if (answer === 'save' && !(await tab.save())) return false;
    }
    tab.header.remove();
    tab.element.remove();
    tabs.delete(id);
    tab.onClose?.();  // a tab may release what its view holds (a terminal tab just detaches)
    if (activeId === id) {
      const next = [...tabs.keys()].pop();
      if (next) activate(next);
      else {
        activeId = null;
        empty.hidden = false;
        onChange();
      }
    } else onChange();
    return true;
  }

  return {
    has: (id) => tabs.has(id),
    get: (id) => tabs.get(id),
    all: () => [...tabs.values()],
    activate,
    add(tab) {
      tab.header = headerFor(tab);
      // A state class (dirty, idle, has-errors) on the header and the view: it sets their frame.
      tab.mark = (name, on) => {
        tab.header.classList.toggle(name, on);
        tab.element.classList.toggle(name, on);
      };
      tab.markDirty = (dirty) => tab.mark('dirty', dirty);
      tabs.set(tab.id, tab);
      bar.append(tab.header);
      views.append(tab.element);
      activate(tab.id);
    },
    close: closeTab,
    // The active tab, as its × and a click on it would.
    closeActive: () => tabs.has(activeId) && requestClose(tabs.get(activeId)),
    cycleActive: () => tabs.has(activeId) && cycle(tabs.get(activeId)),
    // Close every tab, asking for each dirty one; false if one was kept open.
    async closeAll() {
      for (const id of [...tabs.keys()]) if (!(await closeTab(id))) return false;
      return true;
    },
    anyDirty: () => [...tabs.values()].some((tab) => tab.isDirty()),
    openIds: () => [...tabs.keys()],
    activeId: () => activeId,
  };
}
