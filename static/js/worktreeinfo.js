// The information panel beside the actions, by mode. Above everything, in both: the user details and, for a git
// worktree, its place in the repository. Change mode (the Changed view): the branch, its remote
// branch and how far it is, the pull request (from a plugin), what is changed, the last commits. Regular mode
// (All files): the branch, the pull request in one line, and the last LLM notes. Only what is known
// is shown.

import { element } from './dom.js';
import { doneButton, notePlace, replyBlock } from './note.js';
import { isStaged } from './status.js';

const SHOWN_NOTES = 3;

function remoteLine(upstream) {
  if (!upstream) return 'No remote branch (not pushed, or not tracking one).';
  const { name, ahead, behind } = upstream;
  const distance = [ahead && `${ahead} ahead`, behind && `${behind} behind`].filter(Boolean).join(', ');
  return `${name} · ${distance || 'in sync'} (as last fetched)`;
}

function pullRequestLines(pr) {
  const state = [pr.state, pr.draft && 'draft', pr.review].filter(Boolean).join(', ');
  const link = element('a', { href: pr.url, target: '_blank', rel: 'noopener noreferrer', text: `#${pr.number}` });
  const lines = [element('p', {}, link, ` ${pr.title}`), element('p', { class: 'muted', text: `${state} · ${pr.base} ← ${pr.head}` })];
  if (pr.checks) lines.push(element('p', { class: 'muted', text: `checks: ${pr.checks}` }));
  return lines;
}

function changeLine(changes) {
  if (!changes.length) return 'Nothing changed.';
  const untracked = changes.filter(({ code }) => code === '??').length;
  const staged = changes.filter(({ code }) => code !== '??' && isStaged(code)).length;
  const counts = [`${changes.length} changed`, staged && `${staged} staged`, untracked && `${untracked} untracked`];
  return counts.filter(Boolean).join(', ');
}

// Change mode.
function gitLines(info, changes) {
  const parts = [element('h3', { text: 'Branch' }), element('p', { text: info.branch })];
  parts.push(element('h3', { text: 'Remote' }), element('p', { text: remoteLine(info.upstream) }));
  if (info.pull_request) parts.push(element('h3', { text: 'Pull request' }), ...pullRequestLines(info.pull_request));
  parts.push(element('h3', { text: 'Changes' }), element('p', { text: changeLine(changes) }));
  if (info.commits.length) {
    const items = info.commits.map(({ hash, subject, when }) =>
      element('li', {}, element('code', { text: hash }), element('span', { class: 'subject', text: subject, title: subject }), element('span', { class: 'when', text: when })),
    );
    parts.push(element('h3', { text: 'Last commits' }), element('ul', {}, ...items));
  }
  return parts;
}

// The newest notes first; a click edits one, its Done button clears it. With none, a button to leave one on the worktree.
function noteLines(notes, { add, edit, changed }) {
  const parts = [element('h3', { text: 'LLM notes' })];
  if (!notes.length) {
    const button = element('button', { type: 'button', class: 'small add-note', text: 'Add a note' });
    button.addEventListener('click', add);
    parts.push(button);
    return parts;
  }
  const items = notes.slice(-SHOWN_NOTES).reverse().map((note) => {
    const item = element(
      'button',
      { type: 'button', class: 'note-item', title: 'Edit or delete' },
      element('span', { class: 'note-place', text: notePlace(note) }),
      element('span', { class: 'note-text', text: note.text }),
      replyBlock(note),
    );
    item.addEventListener('click', () => edit(note));
    return element('li', {}, item, doneButton(note, changed));
  });
  parts.push(element('ul', { class: 'notes' }, ...items));
  if (notes.length > SHOWN_NOTES) parts.push(element('p', { class: 'muted', text: `${notes.length - SHOWN_NOTES} older not shown` }));
  return parts;
}

// Git's identities for commits in this worktree: author and committer, name and email. Shown above everything.
function userLines(info) {
  const user = info.user;
  if (!user) return [];
  const rows = [
    ['Name', user.author.name],
    ['Email', user.author.email],
    ['Committer name', user.committer.name],
    ['Committer email', user.committer.email],
  ];
  return [
    element('h3', { text: 'User details' }),
    ...rows.map(([label, value]) => element('p', {}, element('span', { class: 'muted', text: `${label}: ` }), value)),
  ];
}

// Where this checkout sits among the repository's worktrees: the main one, or a linked one and where the main is.
function placeLines(info) {
  if (info.kind === 'main') return [element('h3', { text: 'Worktree' }), element('p', { text: 'Main worktree of the repository' })];
  if (info.kind === 'linked' && info.main_worktree) {
    return [element('h3', { text: 'Worktree' }), element('p', {}, 'Linked worktree, main: ', element('code', { text: info.main_worktree }))];
  }
  return [];
}

// Regular mode: where the work is, in two lines.
function branchLines(info) {
  const parts = [element('h3', { text: 'Branch' }), element('p', { text: info.branch })];
  const pr = info.pull_request;
  if (pr) {
    const link = element('a', { href: pr.url, target: '_blank', rel: 'noopener noreferrer', text: `#${pr.number}` });
    parts.push(element('p', { class: 'muted' }, link, ` ${pr.state}${pr.draft ? ', draft' : ''}`));
  }
  return parts;
}

// mode: 'changed' (change mode) or 'all' (regular mode). handlers: add() a note on the worktree, edit(note).
export function renderWorktreeInfo(panel, { info, notes, changes, mode }, handlers) {
  const parts = [
    ...userLines(info),
    ...placeLines(info),
    ...(mode === 'changed'
      ? (info.branch ? gitLines(info, changes) : [])
      : [...(info.branch ? branchLines(info) : []), ...noteLines(notes, handlers)]),
  ];
  panel.replaceChildren(...parts);
  panel.hidden = parts.length === 0;
}
