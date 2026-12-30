// Inside the preview frame: select text and a small "note" button floats at the selection's end; pressing it asks
// the editor to leave an LLM note on this file, with the selection as the note's quote (the editor anchors the
// quote to the file's lines). The frame has no origin and no API access: all it can do is tell its parent what was
// selected.

const fab = document.createElement('button');
fab.type = 'button';
fab.className = 'note-fab';
fab.textContent = 'note';
fab.title = 'Leave an LLM note on this selection';
fab.addEventListener('mousedown', (event) => event.preventDefault());  // keep the selection while pressing
fab.addEventListener('click', () => {
  const text = String(window.getSelection()?.toString() ?? '').trim();
  hide();
  window.getSelection()?.removeAllRanges();
  if (text) window.parent.postMessage({ type: 'note', text }, '*');
});

function hide() {
  fab.remove();
}

function place() {
  const selection = window.getSelection();
  const text = selection && !selection.isCollapsed && selection.rangeCount ? selection.toString().trim() : '';
  if (!text) return hide();
  const rect = selection.getRangeAt(0).getBoundingClientRect();
  if (!rect.width && !rect.height) return hide();
  fab.style.top = `${Math.max(rect.bottom + 4, 0)}px`;
  fab.style.left = `${Math.max(Math.min(rect.right - 20, window.innerWidth - 64), 0)}px`;
  if (!fab.isConnected) document.body.append(fab);
}

document.addEventListener('mouseup', place);
document.addEventListener('keyup', (event) => { if (event.key === 'Shift') place(); });
document.addEventListener('mousedown', (event) => { if (!fab.contains(event.target)) hide(); });
window.addEventListener('scroll', hide, { passive: true });
