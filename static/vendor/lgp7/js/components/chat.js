// A chat window, as Windows Phone 7's messaging was: square bubbles with a CSS-drawn square tail
// (a 45°-rotated square — down at the bottom-right of yours, up at the top-left of theirs), your own
// messages right on the accent colour, the others' left on the surface, a composer (field + send) below.
// Messages are [who, text] pairs or { who, text, when } objects; `me` says which sender is yours.
// Message text renders as Markdown by default (images from links included) — pass `render: (text) =>
// node` to replace the renderer, or render plain text with `render: (t) => t`.
// Sending fires onSend(text) and clears the field — append it yourself with add(me, text), or
// answer later and add the reply when it arrives. add/set scroll the log to the bottom.

import { element } from '../dom.js';
import { renderMarkdown } from './markdown.js';

export function createChat({ messages = [], me = 'you', placeholder = 'message', sendLabel = 'send', onSend, render } = {}) {
  const renderText = render ?? ((text) => renderMarkdown(text));
  const list = element('div', { class: 'chat-messages', role: 'log', 'aria-live': 'polite' });
  const input = element('input', { class: 'field', type: 'text', placeholder, 'aria-label': placeholder });
  const sendButton = element('button', { type: 'button', class: 'primary', text: sendLabel });
  const el = element('div', { class: 'chat' },
    list,
    element('div', { class: 'chat-composer' }, input, sendButton));

  const normalize = (msg) => Array.isArray(msg) ? { who: msg[0], text: msg[1], when: msg[2] || '' } : { when: '', ...msg };

  function renderOne(msg) {
    const { who, text, when } = normalize(msg);
    return element('div', { class: 'msg' + (who === me ? ' mine' : '') },
      element('div', { class: 'chat-meta' },
        element('span', { class: 'who', text: who }),
        when ? element('span', { class: 'when', text: when }) : null),
      element('div', { class: 'bubble' }, element('div', { class: 'text' }, renderText(text))));
  }
  const scrollDown = () => { list.scrollTop = list.scrollHeight; };

  function add(who, text, when = '') {
    const node = renderOne({ who, text, when });
    list.append(node);
    scrollDown();
    return node;
  }
  function set(msgs) {
    list.replaceChildren(...msgs.map(renderOne));
    scrollDown();
  }
  function send() {
    const text = input.value.trim();
    if (!text) return;
    input.value = '';
    onSend?.(text);
  }
  sendButton.addEventListener('click', send);
  input.addEventListener('keydown', (event) => { if (event.key === 'Enter') send(); });

  set(messages);
  return { el, list, input, sendButton, add, set, send, focus: () => input.focus() };
}
