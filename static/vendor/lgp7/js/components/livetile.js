// Livetiles: Metro flip livetiles. The server renders the two faces, this module only turns the
// plate — the kit stays a dumb component.
//
// Markup contract (see the .livetile styles in components.css):
//   <div class="livetile wide c3" id="…" data-interval="5000" data-flip="off">
//     <div class="livetile-inner">
//       <div class="livetile-face livetile-front">…what shows first…</div>
//       <div class="livetile-face livetile-back">…what shows when turned…</div>
//     </div>
//   </div>
//
// Two ways a livetile turns:
// 1. AUTO — attachLiveTiles(root) schedules every livetile on its own: intervalMs ± jitterMs,
//    re-randomized per turn (default 5000 ± 2000, per-livetile override data-interval).
//    A livetile marked data-flip="off" is static: it is never scheduled.
// 2. COMMAND — flipLiveTile(livetile) / flipLiveTiles(root) turn plates on demand (e.g. when the
//    livetile's data was updated). They work on data-flip="off" livetiles too.
//
// Every turn (auto or command) fires a `livetileupdate` CustomEvent (bubbles) on the livetile,
// so a face can refresh itself every turn, e.g. with htmx:
//   <span hx-get="/views/12/value" hx-trigger="livetileupdate from:closest .livetile" hx-target="this">
//
// attachLiveTiles(root, opts) is idempotent and re-callable after DOM swaps (htmx:afterSwap).

export function attachLiveTiles(root = document, { intervalMs = 5000, jitterMs = 2000, event = 'livetileupdate' } = {}) {
  for (const livetile of root.querySelectorAll('.livetile')) {
    if (livetile.dataset.flipBound) continue;
    livetile.dataset.flipBound = '1';
    if (livetile.dataset.flip === 'off') continue;  // static livetile: command-flip only
    const perTile = parseInt(livetile.dataset.interval || '', 10);
    const base = Number.isFinite(perTile) ? perTile : intervalMs;
    const turn = () => {
      if (!livetile.isConnected) return;   // livetile was swapped out — stop the chain
      flipLiveTile(livetile, { event });
      const wait = base + Math.round((Math.random() * 2 - 1) * jitterMs);
      setTimeout(turn, Math.max(500, wait));
    };
    const first = base + Math.round((Math.random() * 2 - 1) * jitterMs);
    setTimeout(turn, Math.max(500, first));
  }
}

// Command: turn one plate now (toggles .flipped, fires the event). Safe on any .livetile,
// including data-flip="off" ones.
export function flipLiveTile(livetile, { event = 'livetileupdate' } = {}) {
  if (!livetile || !livetile.classList || !livetile.classList.contains('livetile')) return;
  livetile.classList.toggle('flipped');
  livetile.dispatchEvent(new CustomEvent(event, { bubbles: true }));
}

// Command: turn every plate under root (e.g. a whole livetiles strip after an update).
export function flipLiveTiles(root = document, opts = {}) {
  for (const livetile of root.querySelectorAll('.livetile')) flipLiveTile(livetile, opts);
}
