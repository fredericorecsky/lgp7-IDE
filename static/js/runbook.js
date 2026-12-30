// A runbook is one Markdown entity (frontmatter `type: ops.runbook`): every fenced code block in the body is a
// step's command, the paragraph (or heading) right before the block what the command does. The editor renders the
// Markdown itself — the steps are the rendered code blocks, in document order; a done checkbox, a result field and
// the copy button (which also ticks the step) are wired onto each block.
//
// Two placements share the pieces:
//   runbookDoc(html, steps, handlers) — the rendered Markdown with the step interactions wired. Pure and portable:
//     the markup contract is .runbook-doc-body with the server's .codeblock per step plus .step-tools; the CSS is
//     token-only (.runbook-* in app.css); handlers are callbacks. It can move to the vendored design
//     (static/vendor/lgp7) as a component.
//   runbookView(note, …) — a runbook note on the Notes page: title row over the split, the Markdown on the left,
//     a terminal of its own for the note on the right (spawned fresh, killed when the view closes).
//   runbookFilePane(worktree, file) — a Markdown FILE with the frontmatter, opened as a tab: the same split as a
//     note runbook (document left, the file's own terminal right), filling the whole tab like any other view. The
//     step state lives in memory only (the file is never written) and the tab's cycle adds the source editor.

import { attachCodeblockCopy, copyText, element, openModal, renderMarkdown } from '/static/vendor/lgp7/js/index.js';
import { fileTerm, noteStep, noteTerm, noteVars, termPaste } from './api.js';
import { onCommands } from './events.js';
import { termView } from './term.js';

// The frontmatter block, mirroring editor/runbook.py: --- \n key: value … \n ---  (a `vars:` key takes the
// indented name: value lines after it as a nested block).
const FRONTMATTER = /^---\r?\n([\s\S]*?)\r?\n---(?:\r?\n|$)/;

export function runbookFrontmatter(text) {
  const match = FRONTMATTER.exec(text || '');
  if (!match) return null;
  const data = {};
  const lines = match[1].split(/\r?\n/);
  let i = 0;
  while (i < lines.length) {
    const found = /^([A-Za-z_-]+)\s*:\s*(.*)$/.exec(lines[i].trim());
    if (found && found[1].toLowerCase() === 'vars') {
      const vars = {};
      i++;
      while (i < lines.length && (lines[i].startsWith(' ') || lines[i].startsWith('\t') || !lines[i].trim())) {
        const entry = /^([A-Za-z_][A-Za-z0-9_]*)\s*:\s*(.*)$/.exec(lines[i].trim());
        if (entry) vars[entry[1]] = entry[2].trim().replace(/^['"]|['"]$/g, '');
        i++;
      }
      data.vars = vars;
      continue;
    }
    if (found) data[found[1].toLowerCase()] = found[2].trim().replace(/^['"]|['"]$/g, '');
    i++;
  }
  return data;
}

export const isRunbookMarkdown = (text) => runbookFrontmatter(text)?.type === 'ops.runbook';

export const stripFrontmatter = (text) => String(text || '').replace(FRONTMATTER, '');

// Mirror of editor/runbook.py fill(): fill a command's declared ${name} placeholders with values, into parts for
// rendering (a filled part carries its variable for the hover; a missing placeholder stays and is red).
// $${name} escapes to the literal ${name}; $name and ${name:-…} are shell syntax and stay untouched.
const FILL_RE = /(\$*)\$\{([A-Za-z_][A-Za-z0-9_]*)\}/g;
export function fillVarsParts(command, vars, values) {
  const text = String(command || '');
  const parts = [];
  const missing = [];
  let last = 0;
  for (const match of text.matchAll(FILL_RE)) {
    const [whole, dollars, name] = match;
    if (match.index > last) parts.push({ text: text.slice(last, match.index) });
    if (dollars) parts.push({ text: '${' + name + '}' });
    else if ((values || {})[name]) parts.push({ text: String(values[name]), var: name });
    else {
      parts.push({ text: whole, missing: true });
      if (!missing.includes(name)) missing.push(name);
    }
    last = match.index + whole.length;
  }
  if (last < text.length) parts.push({ text: text.slice(last) });
  return { parts, missing };
}

export const fillVars = (command, vars, values) => {
  const { parts, missing } = fillVarsParts(command, vars, values);
  return { text: parts.map((part) => part.text).join(''), missing };
};

// The Markdown entity built from structured steps (a note saved before the entity form, an edit fallback).
export function stepsToMarkdown(title, steps) {
  const lines = ['---', 'type: ops.runbook', `title: ${String(title || '').replace(/\s+/g, ' ').trim()}`, '---'];
  for (const step of steps || []) {
    if (step.text) lines.push('', step.text);
    lines.push('', '```sh', String(step.command ?? '').trimEnd(), '```');
  }
  return lines.join('\n') + '\n';
}

// The rendered runbook document. md: the vendored renderMarkdown element of the runbook's Markdown (its code
// blocks already carry their copy buttons). steps: [{done, result, command?}] aligned with the code blocks in
// document order. varsInfo: {vars, values} when the runbook declares vars: — the blocks then show the command
// FILLED (filled parts underlined, hover names the variable; a valueless variable stays red and blocks copy and
// to-terminal). handlers: onStepDone(n, done), onStepResult(n, result), onCopyTick(n), onToTerminal(n, command, values).
// Returns the <article>.
export function runbookDoc(md, steps, handlers, varsInfo = null) {
  const doc = element('article', { class: 'doc runbook-doc-body' });
  doc.append(md);
  // The vendored copy wiring attaches here (not only at the document level), so the tick handler below can
  // stopPropagation and the copy still runs exactly once.
  attachCodeblockCopy(doc);
  const blocks = [...doc.querySelectorAll('.codeblock')];
  const hasVars = varsInfo && Object.keys(varsInfo.vars || {}).length > 0;

  blocks.forEach((block, index) => {
    const n = index + 1;
    const step = steps[index] || {};
    block.dataset.step = String(n);
    const check = element('input', { type: 'checkbox', 'aria-label': `Step ${n} done` });
    check.checked = Boolean(step.done);
    check.addEventListener('change', () => handlers.onStepDone(n, check.checked));
    const result = element('button', { type: 'button', class: 'small step-result', text: 'result', title: `Paste step ${n}'s output` });
    result.addEventListener('click', async (event) => {
      event.stopPropagation();
      const answer = await resultModal(n, step.result || '');
      if (answer !== null) handlers.onStepResult(n, answer);
    });
    // "to terminal": bracketed-pastes the command into the runbook's own terminal — nothing runs until Enter; the
    // command's output lands in the step's result by itself (the server captured it), shown in the status line.
    const status = element('span', { class: 'step-status muted', text: '' });
    const toTerm = element('button', { type: 'button', class: 'small step-to-term', text: 'to terminal', title: "Bracketed-paste into the runbook's terminal — runs on Enter" });
    toTerm.addEventListener('click', (event) => {
      event.stopPropagation();
      const command = block.querySelector('pre')?.textContent ?? '';
      copyText(command);  // still on the clipboard too
      status.textContent = 'running…';
      handlers.onToTerminal?.(n, command, varsInfo?.values);
    });
    // With vars declared, the block shows the command filled; copy and to-terminal use the filled text (the pre's
    // text is rewritten), a valueless variable blocks both.
    let missing = [];
    if (hasVars) {
      const pre = block.querySelector('pre');
      const raw = pre?.textContent ?? step.command ?? '';
      const filled = fillVarsParts(raw, varsInfo.vars, varsInfo.values);
      missing = filled.missing;
      if (pre) {
        pre.textContent = '';
        for (const part of filled.parts) {
          if (!part.var && !part.missing) { pre.append(part.text); continue; }
          const span = element('span', { text: part.text });
          if (part.var) { span.className = 'var-fill'; span.title = part.var; }
          else span.className = 'var-missing';
          pre.append(span);
        }
      }
      if (missing.length) {
        block.querySelector('button.copy')?.setAttribute('disabled', '');
        toTerm.disabled = true;
        toTerm.title = `fill ${missing.map((name) => '`' + name + '`').join(', ')} first`;
      }
    }
    // The step tools sit in the block's own header row, next to the copy button.
    block.prepend(element('span', { class: 'step-tools' },
      element('label', { class: 'step-done' }, check, ' done'), result, toTerm, status));
    if (step.result) block.insertAdjacentElement('afterend', element('blockquote', { class: 'step-result-text', text: step.result }));
  });

  // A copy click also ticks the step ("I took this command"). The vendored handler on this doc already copied;
  // stopPropagation keeps the document-level copy from firing a second time.
  doc.addEventListener('click', (event) => {
    const button = event.target.closest('.codeblock > button.copy');
    if (!button) return;
    event.stopPropagation();
    const n = blocks.indexOf(button.closest('.codeblock')) + 1;
    if (n) handlers.onCopyTick(n);
  });

  return doc;
}

// The server's step_output command (a pasted step's command finished in its terminal): the step line shows
// "exit N · Xs" and, for a file runbook (whose steps live in the page), the output becomes the result block.
export function applyStepOutput(doc, { step, exit, seconds, output }) {
  const block = doc?.querySelector(`.codeblock[data-step="${step}"]`);
  if (!block) return;
  const status = block.querySelector('.step-status');
  if (status) status.textContent = `exit ${exit} · ${seconds}s`;
  if (output && !block.nextElementSibling?.classList.contains('step-result-text')) {
    block.insertAdjacentElement('afterend', element('blockquote', { class: 'step-result-text', text: output }));
  }
}

// The vars form: one field per declared variable, the stored value over the frontmatter default; a change applies
// to every step at once (onChange(values)); "save as defaults" (notes only) rewrites the Markdown's vars: block.
function varsForm(vars, values, { onChange, onSave }) {
  const names = Object.keys(vars || {});
  if (!names.length) return null;
  const current = Object.fromEntries(names.map((name) => [name, (values || {})[name] ?? vars[name] ?? '']));
  const row = element('div', { class: 'runbook-vars' });
  for (const name of names) {
    const input = element('input', { class: 'field', type: 'text', value: current[name], placeholder: name, 'aria-label': `variable ${name}` });
    input.addEventListener('change', () => {
      current[name] = input.value;
      onChange(current);
    });
    row.append(element('label', { class: 'runbook-var' }, element('span', { class: 'muted', text: name }), input));
  }
  if (onSave) {
    const save = element('button', { type: 'button', class: 'small', text: 'save as defaults', title: "Rewrite the Markdown's vars: block with these values" });
    save.addEventListener('click', () => onSave(current));
    row.append(save);
  }
  return row;
}

// A terminal of its own for a runbook (never the worktree's shared one). attach() maps the runbook to its
// terminal (note id / worktree+path), so it persists: closing the view only detaches; the server ends it when
// the note is cleared (notes) or on shutdown / an explicit kill (files).
async function noteTerminal(termPane, attach) {
  try {
    const { id } = await attach();
    const term = await termView(id);
    termPane.append(term.element);
    return { id, term };
  } catch (error) {
    termPane.append(element('p', { class: 'muted', text: `no terminal: ${error.message}` }));
    return null;
  }
}

function detachTerminal(attached) {
  attached?.term?.onClose?.();
}

// The runbook note on the Notes page: a title row (back button at the title's level, the title one hierarchy down
// from the view's tab title, Edit/Done at the right) over the split — the Markdown document on the left, the note's
// own terminal on the right (persists while the note exists). worktree: for the terminal.
// Returns { element, onShow, onClose, refresh } — refresh(freshNote) re-renders the Markdown only.
export async function runbookView(note, { worktree, onBack, onChanged, onEdit, onDone }) {
  let current = note;
  const termPane = element('div', { class: 'pane runbook-term' });

  const back = element('button', { type: 'button', class: 'small', text: '←', title: 'Back to the notes list', 'aria-label': 'Back to the notes list' });
  back.addEventListener('click', () => onBack());
  const title = element('h3', { class: 'runbook-title', text: current.title || 'runbook' });
  const edit = element('button', { type: 'button', class: 'small', text: 'Edit' });
  edit.addEventListener('click', () => onEdit(current));
  const done = element('button', { type: 'button', class: 'small', text: 'Done', title: 'Done with this runbook — clear it' });
  done.addEventListener('click', () => onDone(current));
  const titleRow = element('div', { class: 'runbook-title-row' }, back, title, edit, done);
  // The ludicrama track pans on section clicks; the title row's buttons (← pans left) must not trigger that.
  titleRow.addEventListener('click', (event) => event.stopPropagation());

  const docPane = element('div', { class: 'pane runbook-doc' });
  const varsSlot = element('div', {});
  const body = element('div', { class: 'runbook-body' }, docPane, termPane);
  const page = element('div', { class: 'runbook' }, titleRow, varsSlot, body);

  const attached = await noteTerminal(termPane, () => noteTerm(worktree, current.id));

  let doc = null;
  const handlers = {
    onStepDone: async (n, done) => { await noteStep(current.id, n, { done }); onChanged?.(); },
    onStepResult: async (n, result) => { await noteStep(current.id, n, { result }); onChanged?.(); },
    onCopyTick: (n) => { noteStep(current.id, n, { done: true }).then(() => onChanged?.()).catch(() => {}); },
    onToTerminal: (n, command, values) => {
      if (!attached) return;
      termPaste(attached.id, { note: current.id, step: n, text: command, values }).catch(() => {});
    },
    onVars: (values) => { noteVars(current.id, values).then(() => onChanged?.()).catch(() => {}); },
    onSaveVars: (values) => { noteVars(current.id, values, true).then(() => onChanged?.()).catch(() => {}); },
  };
  // A pasted step's command finished in the terminal: the status line (the result itself comes with the notes
  // command, which re-renders this view).
  const offCommands = onCommands((command) => {
    if (command.action === 'step_output' && command.note === current.id) applyStepOutput(doc, command);
  });
  async function render() {
    const md = renderMarkdown(stripFrontmatter(current.text || stepsToMarkdown(current.title, current.steps)));
    title.textContent = current.title || 'runbook';
    varsSlot.replaceChildren();
    const form = varsForm(current.vars || {}, current.values || {}, handlers);
    if (form) varsSlot.append(form);
    doc?.remove();
    doc = runbookDoc(md, current.steps || [], handlers, { vars: current.vars || {}, values: current.values || {} });
    docPane.append(doc);
  }

  await render();
  return {
    element: page,
    onShow: () => attached?.term?.onShow?.(),
    onClose: () => { offCommands(); detachTerminal(attached); },
    refresh: async (fresh) => { current = fresh; await render(); },
  };
}

// A Markdown file with the runbook frontmatter, opened as a tab: the same side-by-side split as a note runbook
// (document left, the file's own terminal right — persisted per worktree+path while the server runs), filling the
// whole tab. The step state is in memory only — ticking a step never writes the file. Returns the pane view.
export async function runbookFilePane(worktree, path, file) {
  const termPane = element('div', { class: 'pane runbook-term' });
  const docPane = element('div', { class: 'pane runbook-doc' });
  const varsSlot = element('div', {});
  const body = element('div', { class: 'runbook-body' }, docPane, termPane);
  const page = element('div', { class: 'runbook runbook-file' }, varsSlot, body);

  const attached = await noteTerminal(termPane, () => fileTerm(worktree, path));
  const frontmatter = runbookFrontmatter(file.text) || {};
  const vars = frontmatter.vars || {};  // declared variables
  const values = {};  // filled values, in memory only — the file is never written
  const steps = [];  // in-memory: [{done, result}] per code block
  let doc = null;
  const handlers = {
    onStepDone: (n, done) => { (steps[n - 1] ??= {}).done = done; },
    onStepResult: (n, result) => { (steps[n - 1] ??= {}).result = result; render(); },
    onCopyTick: (n) => { (steps[n - 1] ??= {}).done = true; render(); },
    onToTerminal: (n, command, vals) => {
      if (!attached) return;
      termPaste(attached.id, { worktree, path, step: n, text: command, values: vals }).catch(() => {});
    },
    onVars: (vals) => { Object.assign(values, vals); render(); },
  };
  // A pasted step's command finished in the terminal: the captured output becomes the step's result (the steps
  // are in memory here — the file is never written) and the step line shows the exit status.
  const offCommands = onCommands((command) => {
    if (command.action === 'step_output' && command.worktree === worktree && command.path === path) {
      (steps[command.step - 1] ??= {}).result = command.output;
      render().then(() => applyStepOutput(doc, command));
    }
  });
  async function render() {
    const md = renderMarkdown(stripFrontmatter(file.text));
    varsSlot.replaceChildren();
    const form = varsForm(vars, values, handlers);  // no "save as defaults": a file's Markdown is the user's to edit
    if (form) varsSlot.append(form);
    doc?.remove();
    doc = runbookDoc(md, steps, handlers, { vars, values });
    docPane.append(doc);
  }
  await render();
  return {
    element: page,
    isDirty: () => false,
    save: async () => true,
    onShow: () => attached?.term?.onShow?.(),
    onClose: () => { offCommands(); detachTerminal(attached); },
  };
}

// The result a step produced: a small dialog with one field. null when cancelled.
async function resultModal(n, initial) {
  const field = element('textarea', { class: 'field', rows: '4', placeholder: 'Paste the output… (empty clears it)', 'aria-label': `Result of step ${n}` });
  field.value = initial;
  const answer = await openModal({
    title: `Step ${n} — result`,
    content: [field],
    buttons: [
      { label: 'Cancel', value: 'cancel' },
      { label: 'Save', value: 'ok', primary: true },
    ],
    size: 'medium',
    onOpen: () => field.focus(),
  });
  return answer === 'ok' ? field.value : null;
}
