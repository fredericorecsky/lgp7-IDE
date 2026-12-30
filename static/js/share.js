// Sharing this page with the other clients of the server (the MCP client): it publishes what it shows (worktree,
// tabs, selection, unsaved text) and carries out the tab commands it is sent. The server keeps it in memory only.
// The commands arrive on the page's one SSE stream (events.js), together with all terminal output.

import { publishView } from './api.js';
import { onCommands, startEvents } from './events.js';

export { startEvents };

const PUBLISH_DELAY_MS = 300;

// schedule() publishes the view a moment later, once a burst of edits or cursor moves has settled.
export function createViewPublisher({ worktree, tabs }) {
  let timer = null;

  function view() {
    const active = tabs.get(tabs.activeId());
    const unsaved = {};
    for (const tab of tabs.all()) if (tab.path && tab.text && tab.isDirty()) unsaved[tab.path] = tab.text();
    return {
      worktree: worktree(),
      tabs: tabs.openIds(),
      active: tabs.activeId(),
      selection: active?.selection?.() ?? null,
      unsaved,
    };
  }

  return {
    schedule() {
      if (!worktree()) return;
      clearTimeout(timer);
      timer = setTimeout(() => publishView(view()).catch(() => {}), PUBLISH_DELAY_MS);
    },
  };
}

// Commands for as long as the page is open, on the one SSE stream started with startEvents(); onCommand gets each
// one ({action, kind, path, worktree}).
export function listenForCommands(onCommand) {
  onCommands(onCommand);
}
