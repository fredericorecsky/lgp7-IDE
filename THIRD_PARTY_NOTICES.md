# Third-party notices

The editor includes (vendors) the code and fonts below in `static/vendor`, each under its own licence, unchanged.
Their files are checked against `static/vendor/SHA256SUMS` (`make vendor-check`) and downloaded again by
`make vendor`.

## Vendored code

| Component | Version | Files | Licence | Licence text |
|---|---|---|---|---|
| CodeMirror 5, with its language modes and colour themes | 5.65.16 | `codemirror.min.*`, `simple.min.js`, the mode files (`python.min.js` … `clojure.min.js`), the theme stylesheets (`material-darker.min.css` … `tomorrow-night-eighties.min.css`) | MIT | `static/vendor/licenses/codemirror-LICENSE.txt` |
| Mermaid | 12.4.1 | `mermaid.min.js` | MIT | `static/vendor/licenses/mermaid-LICENSE.txt`, and Mermaid's own notices in `static/vendor/licenses/mermaid-THIRD_PARTY_NOTICES.txt` |

`mermaid.min.js` is Mermaid's published bundle: it contains Mermaid's dependencies, as its `package.json` lists
them. Their licences, as declared in their npm metadata:

| Package | Licence |
|---|---|
| @braintree/sanitize-url, @iconify/utils, @mermaid-js/parser, @upsetjs/venn.js, cytoscape, cytoscape-cose-bilkent, cytoscape-fcose, dagre-d3-es, dayjs, es-toolkit, katex, marked, roughjs, stylis, ts-dedent | MIT |
| d3 | ISC |
| d3-sankey | BSD-3-Clause |
| chevrotain | Apache-2.0 |
| dompurify | MPL-2.0 or Apache-2.0 |
| elkjs | EPL-2.0 or GPL-3.0-or-later (used under EPL-2.0) |
| khroma | none declared in its npm metadata; see its repository |

## Vendored fonts

In `static/vendor/fonts`, the latin subset from [Fontsource](https://fontsource.org), each beside its licence text
(`LICENSE-<font>.txt`).

| Font | Version (Fontsource) | Licence |
|---|---|---|
| JetBrains Mono | 5.3.0 | SIL Open Font License 1.1 |
| IBM Plex Mono | 5.3.0 | SIL Open Font License 1.1 |
| Source Code Pro | 5.3.1 | SIL Open Font License 1.1 |
| Cascadia Code | 5.3.0 | SIL Open Font License 1.1 |
| Ubuntu Mono | 5.3.0 | Ubuntu Font Licence 1.0 |
| Selawik | 5.2.1 | SIL Open Font License 1.1 |
| VT323 | 5.3.0 | SIL Open Font License 1.1 |

## Installed, not included

These are not part of the editor: `make venv` and `make plugins-venv` install them from PyPI, hash-checked, into
separate venvs.

| Package | Used by | Licence | How |
|---|---|---|---|
| Markdown | the Markdown preview | BSD-3-Clause | imported by the editor |
| ruff | the `ruff` plugin's fallback | MIT | run as a separate program |
| pglast | the `sql` plugin | GPL-3.0-or-later | run as a separate program (`plugins/helpers/sql_parse.py`), never imported by the editor |
| yamllint, with PyYAML (MIT) and pathspec (MPL-2.0) | the `yaml_lint` plugin | GPL-3.0-or-later | run as a separate program (`plugins/helpers/yaml_check.py`), never imported by the editor |

Plugins also run programs installed on the machine (git, terraform, docker, openssl, ssh-keygen, gpg, pdfinfo, gh)
under their own licences; none is included.

## The editor's own

`static/themes.css` (the Hacker and Borland colour themes) and everything else outside `static/vendor` are the
editor's own, under the GNU General Public License v3.0 ([LICENSE](LICENSE)). `tests/fixtures/sample.parquet` is
synthetic test data written with pyarrow.
