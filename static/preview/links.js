// Inside the preview frame: a link to a file of the worktree asks the editor to open it; #anchors scroll as usual.
// The frame has no origin and no API access: all it can do is tell its parent which path was clicked.

document.addEventListener('click', (event) => {
  const link = event.target.closest('a');
  if (!link || (link.getAttribute('href') || '').startsWith('#')) return;
  event.preventDefault();
  if (link.dataset.path) window.parent.postMessage({ type: 'open', path: link.dataset.path }, '*');
});
