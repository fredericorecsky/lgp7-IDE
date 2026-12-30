// A code block with a copy button. Markup contract (the editor's server-rendered Markdown uses the same):
//   <div class="codeblock"><button class="copy">copy</button><pre>…</pre></div>
// codeblock(code) builds it wired; attachCodeblockCopy(root) wires blocks that arrived as HTML.
// copyText: the async clipboard API first, else execCommand inside the click's user gesture (Safari over
// plain http refuses the async API).

import { element } from '../dom.js';

export async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    const area = element('textarea', { class: 'copy-fallback', readonly: '' });
    area.value = text;
    document.body.append(area);
    area.focus();
    area.select();
    area.setSelectionRange(0, text.length);
    let ok = false;
    try {
      ok = document.execCommand('copy');
    } catch {
      ok = false;
    }
    area.remove();
    return ok;
  }
}

export function codeblock(code, { copy = true } = {}) {
  const pre = element('pre', { text: code });
  if (!copy) return element('div', { class: 'codeblock' }, pre);
  const button = element('button', { type: 'button', class: 'copy', text: 'copy' });
  button.addEventListener('click', async () => {
    const ok = await copyText(pre.textContent);
    button.textContent = ok ? 'copied' : 'select + copy';
    setTimeout(() => { button.textContent = 'copy'; }, 1200);
  });
  return element('div', { class: 'codeblock' }, button, pre);
}

export function attachCodeblockCopy(root) {
  root.addEventListener('click', async (event) => {
    const button = event.target.closest('.codeblock > button.copy');
    if (!button) return;
    const pre = button.parentElement && button.parentElement.querySelector('pre');
    if (!pre) return;
    event.preventDefault();
    const ok = await copyText(pre.textContent);
    button.textContent = ok ? 'copied' : 'select + copy';
    setTimeout(() => { button.textContent = 'copy'; }, 1200);
  });
}
