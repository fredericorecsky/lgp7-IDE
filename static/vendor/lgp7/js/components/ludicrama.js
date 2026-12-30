// The ludicrama — a long horizontal canvas of sections that pans (a parody of the phone "panorama").
//
// A huge title stays fixed over the strip while the sections slide under it, drifting slower (parallax).
// Pan by dragging (mouse), flicking (touch scrolls natively), arrow keys, or clicking a peeking section;
// sections snap to center. The title is not actionable. onChange(index) fires when a section settles.

import { element } from '../dom.js';

// sections: [{ title, content }]; host: the element the ludicrama fills.
export function createLudicrama(host, { title = '', sections = [], onChange } = {}) {
  const titleEl = element('h2', { class: 'ludicrama-title', text: title });
  const head = element('header', { class: 'ludicrama-head' }, titleEl);
  const track = element('div', { class: 'ludicrama-track', tabindex: '0', role: 'region', 'aria-label': title || 'sections' });
  const secs = sections.map((s) => {
    const sec = element('section', { class: 'ludicrama-section', 'aria-label': s.title || '' },
      s.title ? element('h3', { class: 'ludicrama-section-title', text: s.title }) : '',
      s.content ?? '');
    track.append(sec);
    return sec;
  });
  const root = element('div', { class: 'ludicrama' }, head, track);
  host.append(root);

  let index = 0;
  const setIndex = (i) => {
    index = Math.max(0, Math.min(sections.length - 1, i));
    onChange?.(index);
  };
  function go(i) {
    setIndex(i);
    const sec = secs[index];
    track.scrollTo({ left: sec.offsetLeft - (track.clientWidth - sec.offsetWidth) / 2, behavior: 'smooth' });
  }

  // Parallax: the title lags behind the track; when scrolling settles, report the centered section.
  let settleTimer = null;
  track.addEventListener('scroll', () => {
    const max = track.scrollWidth - track.clientWidth;
    const f = max > 0 ? track.scrollLeft / max : 0;
    titleEl.style.transform = `translateX(${-f * 40}px)`;
    clearTimeout(settleTimer);
    settleTimer = setTimeout(() => {
      const mid = track.scrollLeft + track.clientWidth / 2;
      let best = index, bd = Infinity;
      secs.forEach((s, i) => {
        const d = Math.abs(s.offsetLeft + s.offsetWidth / 2 - mid);
        if (d < bd) { bd = d; best = i; }
      });
      if (best !== index) setIndex(best);
    }, 120);
  }, { passive: true });

  // Drag to pan with the mouse (touch pans natively). No pointer capture: capturing retargets the
  // trailing click to the track, and a plain click must reach the section under the pointer. Only a
  // real drag (pointer moved) suppresses the click that trails it, within 150ms.
  let dragging = false, moved = false, startX = 0, startScroll = 0, lastDragEnd = 0;
  track.addEventListener('pointerdown', (e) => {
    if (e.pointerType !== 'mouse') return;
    dragging = true; moved = false; startX = e.clientX; startScroll = track.scrollLeft;
    track.classList.add('dragging');
  });
  window.addEventListener('pointermove', (e) => {
    if (!dragging) return;
    const dx = e.clientX - startX;
    if (Math.abs(dx) > 4) moved = true;
    track.scrollLeft = startScroll - dx;
  });
  const stopDrag = () => {
    if (!dragging) return;
    if (moved) lastDragEnd = Date.now();
    dragging = false;
    track.classList.remove('dragging');
  };
  window.addEventListener('pointerup', stopDrag);
  window.addEventListener('pointercancel', stopDrag);
  track.addEventListener('click', (e) => {
    if (Date.now() - lastDragEnd < 150) return;
    const sec = e.target.closest('.ludicrama-section');
    if (sec && secs.indexOf(sec) !== index) go(secs.indexOf(sec));
  });

  track.addEventListener('keydown', (e) => {
    if (e.key === 'ArrowRight') { e.preventDefault(); go(index + 1); }
    else if (e.key === 'ArrowLeft') { e.preventDefault(); go(index - 1); }
  });

  return {
    el: root, track, sections: secs,
    go, index: () => index,
    setTitle: (t) => { titleEl.textContent = t; track.setAttribute('aria-label', t); },
  };
}
