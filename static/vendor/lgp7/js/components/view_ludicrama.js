// A view ludicrama: the main column as a ludicrama of full views, driven by a side list
// (or any nav of a[data-view] links). Each view lazy-loads its content the first time it
// is panned to; the URL follows via pushState/popstate. Without JS the plain links do
// full-page navigation, so every view also needs a full-page href.
//
//   const pano = createViewLudicrama(host, {
//     title: 'companion',
//     views: [
//       { id: 'pinned', title: 'pinned', href: '/livetiles', url: '/section/livetiles', content: el },  // content = server-rendered first paint (optional)
//       { id: 'log',    title: 'log',    href: '/log',    url: '/section/log' },
//     ],
//     active: 'pinned',            // the view the server rendered into host (optional)
//     nav: document.getElementById('views-nav'),  // optional: links get .current + click pans
//     onChange: (view, i) => {},
//     load: (view, body) => …,     // optional: defaults to fetch(view.url) and swapping
//   });                            // in the returned .sec-body (the url must return the
//                                  // section element itself: <div class="sec-body" data-view="…" id="sec-…">)
//   pano.go('log'); pano.index(); pano.load('pinned');
//
// Depends only on ludicrama.js and dom.js.

import { element } from '../dom.js';
import { createLudicrama } from './ludicrama.js';

export function createViewLudicrama(host, { title = '', views = [], active, nav = null, onChange, load } = {}) {
  const byId = new Map(views.map((v) => [v.id, v]));
  const loaded = new Set();
  // the server renders the active view's section into the host already — adopt it
  const existing = {};
  host.querySelectorAll('.sec-body').forEach((el) => { existing[el.dataset.view] = el; });
  const placeholder = (v) => element('div', { class: 'sec-body sec-placeholder', 'data-view': v.id },
    element('p', { class: 'muted', text: '…' }));

  const defaultLoad = (v, body) => fetch(v.url)
    .then((r) => { if (!r.ok) throw new Error(r.status); return r.text(); })
    .then((html) => {
      const tpl = document.createElement('template');
      tpl.innerHTML = html.trim();
      const sec = tpl.content.firstElementChild;
      if (sec) body.replaceWith(sec); else body.innerHTML = html;
    })
    .catch(() => { loaded.delete(v.id); });   // failed load: allow a retry on the next pan

  const doLoad = (v, i) => {
    if (loaded.has(v.id) || !v.url) return;
    const sec = pano.sections[i];
    const body = sec && sec.querySelector('.sec-body');
    if (!body || !body.classList.contains('sec-placeholder')) return;
    loaded.add(v.id);
    Promise.resolve((load || defaultLoad)(v, body)).catch(() => loaded.delete(v.id));
  };

  const markCurrent = (id) => {
    if (!nav) return;
    nav.querySelectorAll('a[data-view]').forEach((a) => a.classList.toggle('current', a.dataset.view === id));
  };

  let intended = -1;
  const pano = createLudicrama(host, {
    title,
    sections: views.map((v) => ({ title: v.title, content: existing[v.id] || v.content || placeholder(v) })),
    onChange: (i) => {
      const v = views[i];
      if (!v) return;
      if (i !== intended) {
        // a settle report that contradicts the last programmatic go: accept it only if that
        // section is really centered now — an interrupted smooth pan leaves a stale scrollLeft
        // that would otherwise snap the panorama back
        const sec = pano.sections[i];
        const mid = pano.track.scrollLeft + pano.track.clientWidth / 2;
        if (sec && Math.abs(sec.offsetLeft + sec.offsetWidth / 2 - mid) > pano.track.clientWidth / 2) return;
      }
      intended = -1;
      markCurrent(v.id);
      doLoad(v, i);
      if (onChange) onChange(v, i);
    },
  });

  // Pan to a view. Land the scroll directly — snap and smooth off for the assignment — so the
  // track's settle handler then confirms the section instead of re-snapping back to the old one
  // (mandatory scroll-snap + smooth scroll can leave a stale position behind).
  const go = (idOrIndex) => {
    const i = typeof idOrIndex === 'number' ? idOrIndex : views.findIndex((v) => v.id === idOrIndex);
    if (i < 0) return;
    intended = i;
    pano.go(i);
    const sec = pano.sections[i];
    if (!sec) return;
    const track = pano.track;
    track.style.scrollSnapType = 'none';
    track.style.scrollBehavior = 'auto';
    track.scrollLeft = sec.offsetLeft - (track.clientWidth - sec.offsetWidth) / 2;
    track.style.scrollSnapType = '';
    track.style.scrollBehavior = '';
  };

  // start on the server-rendered (active) view, else the first
  const start = Math.max(0, views.findIndex((v) => v.id === (active || host.dataset.active)));
  go(start);
  markCurrent(views[start] && views[start].id);
  doLoad(views[start], start);
  history.replaceState({ view: views[start] && views[start].id }, '');   // Back to this entry restores the start view

  if (nav) {
    nav.addEventListener('click', (e) => {
      const a = e.target.closest('a[data-view]');
      if (!a || !byId.has(a.dataset.view)) return;
      e.preventDefault();
      go(a.dataset.view);
      const v = byId.get(a.dataset.view);
      if (v && v.href) history.pushState({ view: v.id }, '', v.href);
    });
  }
  window.addEventListener('popstate', () => {
    // only react to entries we pushed (or a view hash) — a plain "#" navigation also fires
    // popstate with no state and must not snap the panorama back
    const st = history.state && history.state.view;
    if (st) { go(st); return; }
    const h = (location.hash || '').replace(/^#/, '');
    if (byId.has(h)) go(h);
  });

  return { el: pano.el, pano, go, index: () => pano.index(), load: (id) => { const i = views.findIndex((v) => v.id === id); if (i >= 0) doLoad(views[i], i); } };
}
