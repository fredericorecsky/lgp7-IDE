// Inside the preview frame: a code block's copy button copies the block's code, and says so on the button. The
// frame has no origin, so the async clipboard API is refused here — execCommand inside the click still works.

async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    const area = document.createElement('textarea');
    area.value = text;
    area.setAttribute('readonly', '');
    area.style.position = 'fixed';
    area.style.left = '-9999px';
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

document.addEventListener('click', (event) => {
  const button = event.target.closest('button.copy');
  if (!button) return;
  const pre = button.parentElement && button.parentElement.querySelector('pre');
  if (!pre) return;
  event.preventDefault();
  const text = pre.textContent;
  copyText(text).then((ok) => {
    if (ok) {
      button.textContent = 'copied';
      setTimeout(() => { button.textContent = 'copy'; }, 1500);
    } else {
      // the sandboxed frame's clipboard is refused: ask the editor page to copy it (it can toast the result)
      window.parent.postMessage({ type: 'copy', text }, '*');
    }
  });
});
