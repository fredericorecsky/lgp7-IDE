# Open source used by the editor

The editor stands on open-source work. Everything it **ships** is vendored in `static/vendor`, unchanged, each
component under its own licence with the licence text beside it in `static/vendor/licenses/` (fonts in
`static/vendor/fonts/`). The vendored files are pinned by hash in `static/vendor/SHA256SUMS` —
`make vendor-check` verifies them, `make vendor` downloads them again. The full machine-readable list is
[THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md) in the repository root.

## Vendored code — shipped in `static/vendor`

| Component | Version | What it is here | Licence | Licence text |
|---|---|---|---|---|
| [CodeMirror 5](https://codemirror.net/) | 5.65.16 | the code editor (`codemirror.min.js/.css`), its language modes (`python.min.js`, `javascript.min.js`, …), themes (`material-darker.min.css`, …) and addons (`search.min.js`, `foldgutter.min.js`, …) | MIT | `licenses/codemirror-LICENSE.txt` |
| [xterm.js](https://xtermjs.org/) | 5.5.0 | the terminal tab (`xterm.js`, `xterm.css`) | MIT | `licenses/xterm-LICENSE.txt` |
| xterm.js addon-fit | 0.10.0 | terminal resize to its pane (`addon-fit.js`) | MIT | `licenses/addon-fit-LICENSE.txt` |
| xterm.js addon-canvas | 0.6.0 | the canvas renderer (`addon-canvas.js`) | MIT | `licenses/addon-canvas-LICENSE.txt` |
| [Mermaid](https://mermaid.js.org/) | 12.4.1 | diagrams in the Markdown preview (`mermaid.min.js`) | MIT | `licenses/mermaid-LICENSE.txt` |
| LGP7 design language ("ludi") | v0.4.0 | the whole look and the components — frame, tabs, menus, sheets, modals, tree, toasts (`lgp7/lgp7.css`, `lgp7/js/`) — vendored from the author's own `ludricrous-transport-phone-design` repo, pinned by tag (`LGP7_REF` in the Makefile) | the editor's own, GPL-3.0-or-later | [LICENSE](../LICENSE) |

Mermaid's published bundle also contains its dependencies; their licences, as declared in their npm metadata, are
listed in `licenses/mermaid-THIRD_PARTY_NOTICES.txt` (MIT for most — dompurify MPL-2.0-or-Apache-2.0, elkjs
EPL-2.0, chevrotain Apache-2.0, d3 ISC, d3-sankey BSD-3-Clause, …).

## Vendored fonts — shipped in `static/vendor/fonts`

The latin subsets, from [Fontsource](https://fontsource.org), each beside its licence text (`LICENSE-<font>.txt`):

| Font | Version | Licence |
|---|---|---|
| JetBrains Mono | 5.3.0 | SIL Open Font License 1.1 |
| IBM Plex Mono | 5.3.0 | SIL Open Font License 1.1 |
| Source Code Pro | 5.3.1 | SIL Open Font License 1.1 |
| Cascadia Code | 5.3.0 | SIL Open Font License 1.1 |
| Ubuntu Mono | 5.3.0 | Ubuntu Font Licence 1.0 |
| Selawik (Microsoft's Segoe UI metric-compatible font) | 5.2.1 | SIL Open Font License 1.1 |
| VT323 | 5.3.0 | SIL Open Font License 1.1 |

## Installed, not included

Not part of the shipped editor: `make venv` / `make plugins-venv` install these from PyPI, hash-checked, into separate
venvs — the editor imports or runs them but does not include them:

| Package | Used by | Licence |
|---|---|---|
| Markdown | the Markdown preview | BSD-3-Clause |
| ruff | the `ruff` plugin's fallback | MIT |
| pglast | the `sql` plugin | GPL-3.0-or-later |
| yamllint (with PyYAML, pathspec) | the `yaml_lint` plugin | GPL-3.0-or-later (PyYAML MIT, pathspec MPL-2.0) |

Plugins also run programs already on the machine — git, terraform, docker, openssl, ssh-keygen, gpg, pdfinfo, gh —
under their own licences; none of them is included either.

## A thank-you note

None of this exists without the people who wrote CodeMirror, xterm.js and its addons, Mermaid and everything inside
its bundle, the font designers (JetBrains, IBM, Adobe, Microsoft, the Ubuntu font team), the Fontsource packagers,
and everyone who writes, documents, licenses and maintains free and open-source software. The editor is a small
thing built on top of a great deal of generous work — thank you, all of you. If you make something with it, we hope
it brings you as much joy as building it brought us.
