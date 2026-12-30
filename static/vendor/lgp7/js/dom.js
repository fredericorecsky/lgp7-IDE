// Building elements without innerHTML: text always goes in as text.

export function element(tag, attributes = {}, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(attributes)) {
    if (name === 'class') node.className = value;
    else if (name === 'text') node.textContent = value;
    else node.setAttribute(name, value);
  }
  node.append(...children.filter((child) => child !== null && child !== undefined));
  return node;
}

export function clear(node) {
  node.replaceChildren();
}

// A spacer: an lobby block for vertical rhythm between components. spacer() / spacer('sm') / spacer('lg').
export function spacer(size = '') {
  return element('div', { class: 'spacer' + (size ? ` ${size}` : '') });
}
