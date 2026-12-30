// Worktree → Agent CLI: a client for the agent harness CLI, run headlessly — one `vibe/claude -p` run per question,
// started by the editor in the worktree (or its harness_cwd). The chat itself is the vendored chat component
// (createChat — bubbles, Markdown answers via the safe vendored renderer, the composer); this page only wires
// onSend to one headless run, plus a resume toggle (off = one fresh run, skipping the stored session). What a run
// may do without asking (agent_permission), the harness (agent_cli), the model (agent_model), the chat nickname
// (agent_name), the per-worktree start folder (harness_cwd) and the MCP on/off (agent_mcp, on the Behaviors page)
// are settings — settings.toml/settings.user.toml or MCP set_setting — shown in the page's top line.
//
// The log is PER WORKTREE and lives while this editor page runs: the page is an overlay, so leaving it (a tab, the
// terminal) and coming back re-renders the same history. (The CLI session id is stored server-side per worktree,
// so the agent's own context survives even an editor restart; the visible log is memory only.)

import { createChat, createCheckbox, element } from '/static/vendor/lgp7/js/index.js';
import { getAgentSettings, runAgent } from './api.js';

// worktree -> [{who: 'you'|'agent', text, meta?}] — the transcript of each worktree's Agent CLI page.
const histories = new Map();

export function aiView(worktree) {
  const history = histories.get(worktree) ?? [];
  histories.set(worktree, history);

  // The agent's nickname in the chat (agent_name, a user setting — settings.user.toml or MCP set_setting, not on
  // this screen): the bubbles of its messages carry it.
  let agentName = 'agent';
  const labelOf = (who) => (who === 'agent' ? agentName : who);

  // One fresh run instead of resuming the stored session, for this question only.
  let resumeOn = true;
  const resumeBox = createCheckbox({ label: 'resume session', checked: true, onChange: (v) => { resumeOn = v; } });
  const settingsLine = element('span', { class: 'muted' });
  void getAgentSettings().then((settings) => {
    agentName = settings.agent_name || 'agent';
    const bits = [`permission: ${settings.agent_permission || 'edits'}`];
    if (settings.agent_model) bits.push(`model: ${settings.agent_model}`);
    bits.push(`MCP: ${settings.agent_mcp === 'off' ? 'off' : 'on'}`);
    settingsLine.textContent = bits.join(' · ');
  }, () => {});

  let busy = false;
  const chat = createChat({
    me: 'you',
    placeholder: 'ask the agent… (Enter sends)',
    sendLabel: 'send',
    onSend: (text) => { void ask(text); },
  });
  const page = element('div', { class: 'pane page ai-page' },
    element('div', { class: 'ai-toolbar' }, resumeBox.el, settingsLine),
    chat.el);

  function formatUsage(usage) {
    const parts = [];
    if (usage.cost != null) parts.push(`$${Number(usage.cost).toFixed(4)}`);
    if (usage.num_turns != null) parts.push(`${usage.num_turns} turns`);
    if (usage.cache_pct != null) parts.push(`${usage.cache_pct}% cache`);
    if (usage.total_tokens) parts.push(`${usage.total_tokens} tokens`);
    return parts.join(' · ') || JSON.stringify(usage).slice(0, 80);
  }

  function metaLine(meta) {
    const parts = [];
    if (meta.cli) parts.push(meta.cli);
    if (meta.resumed) parts.push('resumed session');
    if (meta.session_id) parts.push(`session ${String(meta.session_id).slice(0, 8)}`);
    if (meta.usage) parts.push(formatUsage(meta.usage));
    if (meta.session_cost != null) parts.push(`session $${Number(meta.session_cost).toFixed(4)} total`);
    return parts.length ? element('p', { class: 'ai-meta muted', text: parts.join(' · ') }) : null;
  }

  // Render history[shown..] — on open and after each turn, so a page reopened mid-run catches up — and keep the
  // log at its bottom, so opening the page shows the latest answer without scrolling.
  let shown = 0;
  function sync() {
    while (shown < history.length) {
      const message = history[shown++];
      const node = chat.add(labelOf(message.who), message.text);
      const meta = message.meta && metaLine(message.meta);
      if (meta) node.querySelector('.bubble')?.append(meta);
    }
    chat.list.scrollTop = chat.list.scrollHeight;
  }

  async function ask(text) {
    if (busy) return;
    busy = true;
    history.push({ who: 'you', text });
    sync();
    const thinking = chat.add(labelOf('agent'), 'thinking…');
    let entry;
    try {
      // resume: false asks for one fresh run, skipping the stored session (the page's toggle)
      const result = await runAgent({ worktree, prompt: text, resume: resumeOn });
      entry = { who: 'agent', text: result.ok ? result.answer : `run failed: ${result.error || 'unknown error'}`, meta: result };
    } catch (error) {
      entry = { who: 'agent', text: `run failed: ${error.message}` };
    }
    thinking.remove();
    history.push(entry);
    sync();
    busy = false;
  }

  sync();  // reopening the page shows this worktree's history
  return {
    element: element('div', { class: 'view' }, page),
    isDirty: () => false,
    save: async () => true,
    onShow: () => { sync(); chat.focus(); },
  };
}
