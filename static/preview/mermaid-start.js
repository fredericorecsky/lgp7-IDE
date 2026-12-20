// Inside the preview frame, only when the file has a ```mermaid block: draw each one as a diagram.
// One at a time, so a broken diagram shows its error in its own box and the others still draw
// (Mermaid 12's run({suppressErrors}) drew none of them when one was broken).

const dark = window.matchMedia('(prefers-color-scheme: dark)').matches;
window.mermaid.initialize({ startOnLoad: false, securityLevel: 'strict', theme: dark ? 'dark' : 'neutral' });

async function draw() {
  for (const code of document.querySelectorAll('pre > code.language-mermaid')) {
    const box = document.createElement('div');
    box.className = 'mermaid';
    box.textContent = code.textContent;
    code.parentElement.replaceWith(box);
    try {
      await window.mermaid.run({ nodes: [box] });
    } catch (error) {
      box.className = 'mermaid mermaid-error';
      box.textContent = `${error?.message ?? error}`;
    }
  }
}

draw();
