// renderMarkdown(text, { images = true }) -> an element (.md): a safe, dependency-free Markdown subset
// for chat and AI answers — headings, paragraphs with line breaks, lists, bold, italic, inline code,
// fenced code blocks (as .codeblock with a copy button), links, and images from links (`![alt](url)` or a
// bare image URL). Safe by construction: text only ever becomes text nodes (no innerHTML with raw input);
// links open only http(s)/mailto, images only http(s).

import { element } from '../dom.js';
import { codeblock } from './codeblock.js';

const IMG_URL = /\.(png|jpe?g|gif|webp|avif|svg)([?#].*)?$/i;
const LINK_URL = /^(https?:|mailto:)/i;
const IMG_SRC = /^https?:\/\//i;

// inline: `code`, **bold**, *italic*, ![alt](src), [text](href), bare URLs
const INLINE = /(`[^`\n]+`)|(\*\*[^*\n]+\*\*)|(\*[^*\n]+\*)|(!\[([^\]\n]*)\]\(([^)\s]+)\))|(\[([^\]\n]+)\]\(([^)\s]+)\))|(https?:\/\/[^\s<>"')]+)/g;

function inline(parent, text, images) {
  let last = 0;
  INLINE.lastIndex = 0;
  let m;
  while ((m = INLINE.exec(text))) {
    if (m.index > last) parent.append(text.slice(last, m.index));
    const [, code, bold, italic, img, imgAlt, imgSrc, link, linkText, linkHref, bare] = m;
    if (code) parent.append(element('code', { text: code.slice(1, -1) }));
    else if (bold) parent.append(element('strong', { text: bold.slice(2, -2) }));
    else if (italic) parent.append(element('em', { text: italic.slice(1, -1) }));
    else if (img) {
      if (images && IMG_SRC.test(imgSrc)) {
        const src = imgSrc.replace(/[.,;:!?]+$/, '');
        parent.append(element('img', { src, alt: imgAlt, loading: 'lazy' }));
      } else parent.append(`![${imgAlt}](${imgSrc})`);
    } else if (link) {
      if (LINK_URL.test(linkHref)) parent.append(element('a', { href: linkHref, target: '_blank', rel: 'noopener', text: linkText }));
      else parent.append(`[${linkText}](${linkHref})`);
    } else if (bare) {
      const url = bare.replace(/[.,;:!?]+$/, '');
      if (images && IMG_URL.test(url) && IMG_SRC.test(url)) parent.append(element('img', { src: url, alt: url, loading: 'lazy' }));
      else parent.append(element('a', { href: url, target: '_blank', rel: 'noopener', text: url }));
    }
    last = m.index + m[0].length;
  }
  if (last < text.length) parent.append(text.slice(last));
}

export function renderMarkdown(text, { images = true } = {}) {
  const root = element('div', { class: 'md' });
  const lines = String(text ?? '').replace(/\r\n/g, '\n').split('\n');
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    const fence = /^```(\w*)\s*$/.exec(line);
    if (fence) {
      const buf = [];
      i += 1;
      while (i < lines.length && !/^```\s*$/.test(lines[i])) { buf.push(lines[i]); i += 1; }
      i += 1; // closing fence (or end of input)
      root.append(codeblock(buf.join('\n')));
      continue;
    }
    if (!line.trim()) { i += 1; continue; }
    const heading = /^(#{1,3})\s+(.*)$/.exec(line);
    if (heading) {
      const h = element(`h${heading[1].length}`, {});
      inline(h, heading[2], images);
      root.append(h);
      i += 1;
      continue;
    }
    if (/^[-*]\s+/.test(line)) {
      const ul = element('ul', {});
      while (i < lines.length && /^[-*]\s+/.test(lines[i])) {
        const li = element('li', {});
        inline(li, lines[i].replace(/^[-*]\s+/, ''), images);
        ul.append(li);
        i += 1;
      }
      root.append(ul);
      continue;
    }
    const p = element('p', {});
    inline(p, line, images);
    i += 1;
    while (i < lines.length && lines[i].trim() && !/^(```|#{1,3}\s|[-*]\s)/.test(lines[i])) {
      p.append(element('br', {}));
      inline(p, lines[i], images);
      i += 1;
    }
    root.append(p);
  }
  return root;
}
