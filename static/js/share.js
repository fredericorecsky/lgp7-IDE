// Sharing this page with the other clients of the server (the MCP client): it publishes what it shows (worktree,
// tabs, selection, unsaved text) and carries out the tab commands it is sent. The server keeps it in memory only.

import { publishView, waitForCommands } from './api.js';

const PUBLISH_DELAY_MS = 300;
const RETRY_MS = 3000;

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

// Waits for commands for as long as the page is open; onCommand gets each one ({action, kind, path, worktree}).
export async function listenForCommands(onCommand) {
  let last = -1;
  for (;;) {
    try {
      const answer = await waitForCommands(last);
      for (const command of answer.commands) onCommand(command);
      last = answer.last;
    } catch {
      await new Promise((resolve) => setTimeout(resolve, RETRY_MS));
    }
  }
}
