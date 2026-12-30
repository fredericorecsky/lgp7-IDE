"""The vendored files (static/vendor): fetch them and check them. Maintainer tasks, no user needs them:

    python -m editor.vendor            fetch everything and regenerate SHA256SUMS
    python -m editor.vendor --lgp7 v0.5.0   fetch the LGP7 design at another tag (then commit)
    python -m editor.vendor --check    verify against SHA256SUMS (also run by ./lgp7 start and the check command)

Nothing loads from the internet at run time: the editor serves only static/vendor. Themes (the editor's colour
schemes) are checked against cdnjs's SRI hashes when added.
"""

import argparse
import hashlib
import sys
import urllib.request
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
VENDOR = PROJECT / 'static' / 'vendor'
SUMS = VENDOR / 'SHA256SUMS'

CM = 'https://cdnjs.cloudflare.com/ajax/libs/codemirror/5.65.16'
# Mermaid for the Markdown preview: 12.4.1 is the npm tarball's dist/mermaid.min.js (checked against the registry hash).
MERMAID = 'https://cdn.jsdelivr.net/npm/mermaid@12.4.1/dist/mermaid.min.js'
# xterm.js for the terminal tab (MIT), npm UMD builds via jsDelivr: the terminal itself and the fit addon.
XTERM = 'https://cdn.jsdelivr.net/npm/@xterm/xterm@5.5.0'
XTERM_FIT = 'https://cdn.jsdelivr.net/npm/@xterm/addon-fit@0.10.0'
XTERM_CANVAS = 'https://cdn.jsdelivr.net/npm/@xterm/addon-canvas@0.6.0'
# Fonts (Fontsource on jsDelivr, latin subset): package@version and weights. Checked against jsDelivr's
# published SHA-256 when added; licences in static/vendor/fonts.
FONTSOURCE = 'https://cdn.jsdelivr.net/npm/@fontsource'
FONTS = ('jetbrains-mono@5.3.0:400,700', 'ibm-plex-mono@5.3.0:400,700', 'source-code-pro@5.3.1:400,700',
         'ubuntu-mono@5.3.0:400,700', 'cascadia-code@5.3.0:400,700', 'vt323@5.3.0:400', 'selawik@5.2.1:300,400,600')
# The licence texts of the vendored code, from the same npm packages (static/vendor/licenses).
LICENSES = {
    'codemirror@5.65.16/LICENSE': 'codemirror-LICENSE.txt',
    'mermaid@12.4.1/LICENSE': 'mermaid-LICENSE.txt',
    'mermaid@12.4.1/THIRD_PARTY_NOTICES': 'mermaid-THIRD_PARTY_NOTICES.txt',
    '@xterm/xterm@5.5.0/LICENSE': 'xterm-LICENSE.txt',
    '@xterm/addon-fit@0.10.0/LICENSE': 'addon-fit-LICENSE.txt',
    '@xterm/addon-canvas@0.6.0/LICENSE': 'addon-canvas-LICENSE.txt',
}
# The LGP7 design language (github.com/fredericorecsky/ludricrous-transport-phone-design), vendored from its
# dist/ at a tag — one base URL, files listed below.
LGP7_REF = 'v0.4.0'
LGP7_FILES = (
    'lgp7.css', 'fonts.css', 'fonts/LICENSE-selawik.txt', 'fonts/selawik-300.woff2', 'fonts/selawik-400.woff2',
    'fonts/selawik-600.woff2', 'js/index.js', 'js/dom.js', 'js/components/autocomplete.js', 'js/components/chat.js',
    'js/components/checkbox.js', 'js/components/codeblock.js', 'js/components/copy.js', 'js/components/frame.js',
    'js/components/livetile.js', 'js/components/ludicrama.js', 'js/components/markdown.js', 'js/components/menu.js',
    'js/components/modal.js', 'js/components/picker.js', 'js/components/pivot.js', 'js/components/progress.js',
    'js/components/radio.js', 'js/components/slider.js', 'js/components/statusline.js', 'js/components/tabs.js',
    'js/components/toast.js', 'js/components/tree.js', 'js/components/view_ludicrama.js', 'js/components/voidwindo.js',
)

VENDOR_FILES = (
    'codemirror.min.js', 'codemirror.min.css', 'addon/mode/simple.min.js',
    'addon/fold/foldcode.min.js', 'addon/fold/foldgutter.min.js', 'addon/fold/foldgutter.css',
    'addon/fold/brace-fold.min.js', 'addon/fold/comment-fold.min.js', 'addon/fold/indent-fold.min.js',
    'addon/fold/markdown-fold.min.js', 'addon/fold/xml-fold.min.js',
    'addon/dialog/dialog.min.js', 'addon/dialog/dialog.css',
    'addon/search/search.min.js', 'addon/search/searchcursor.min.js', 'addon/search/jump-to-line.min.js',
    'addon/search/matchesonscrollbar.min.js', 'addon/search/matchesonscrollbar.css', 'addon/search/match-highlighter.min.js',
    'addon/edit/matchbrackets.min.js', 'addon/edit/closebrackets.min.js', 'addon/edit/closetag.min.js', 'addon/edit/continuelist.min.js',
    'addon/comment/comment.min.js', 'addon/comment/continuecomment.min.js',
    'addon/selection/active-line.min.js', 'addon/display/placeholder.min.js', 'addon/display/fullscreen.min.js', 'addon/display/fullscreen.css',
    'addon/hint/show-hint.min.js', 'addon/hint/show-hint.css', 'addon/hint/anyword-hint.min.js',
    'theme/material-darker.min.css', 'theme/eclipse.min.css', 'theme/idea.min.css', 'theme/neat.min.css',
    'theme/elegant.min.css', 'theme/solarized.min.css', 'theme/duotone-light.min.css', 'theme/base16-light.min.css',
    'theme/dracula.min.css', 'theme/monokai.min.css', 'theme/nord.min.css', 'theme/darcula.min.css',
    'theme/gruvbox-dark.min.css', 'theme/oceanic-next.min.css', 'theme/ayu-dark.min.css',
    'theme/tomorrow-night-eighties.min.css',
    'mode/python/python.min.js', 'mode/javascript/javascript.min.js', 'mode/xml/xml.min.js', 'mode/yaml/yaml.min.js',
    'mode/markdown/markdown.min.js', 'mode/shell/shell.min.js', 'mode/css/css.min.js', 'mode/sql/sql.min.js',
    'mode/dockerfile/dockerfile.min.js', 'mode/toml/toml.min.js',
    'mode/perl/perl.min.js', 'mode/clike/clike.min.js', 'mode/go/go.min.js', 'mode/rust/rust.min.js', 'mode/ruby/ruby.min.js',
    'mode/lua/lua.min.js', 'mode/htmlmixed/htmlmixed.min.js', 'mode/php/php.min.js', 'mode/properties/properties.min.js',
    'mode/nginx/nginx.min.js', 'mode/diff/diff.min.js', 'mode/jinja2/jinja2.min.js', 'mode/groovy/groovy.min.js',
    'mode/protobuf/protobuf.min.js', 'mode/powershell/powershell.min.js', 'mode/cmake/cmake.min.js', 'mode/swift/swift.min.js',
    'mode/r/r.min.js', 'mode/haskell/haskell.min.js', 'mode/erlang/erlang.min.js', 'mode/clojure/clojure.min.js',
)


def _fetch(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(url, timeout=60) as response:
        dest.write_bytes(response.read())


def check() -> list[str]:
    """The vendored files that are missing or do not match SHA256SUMS (empty when all match)."""
    if not SUMS.exists():
        return ['SHA256SUMS missing']
    bad = []
    for line in SUMS.read_text(encoding='utf-8').splitlines():
        digest, name = line.split(maxsplit=1)
        path = VENDOR / name.lstrip('*')
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            bad.append(name.lstrip('*'))
    return bad


def _rehash() -> int:
    lines = []
    for path in sorted(VENDOR.rglob('*')):
        if path.is_file() and path.name != 'SHA256SUMS':
            lines.append(f'{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.relative_to(VENDOR).as_posix()}')
    SUMS.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    return len(lines)


def fetch(lgp7_ref: str = LGP7_REF) -> None:
    """Download CodeMirror, Mermaid, xterm, the fonts, the licences and the LGP7 design; then re-hash."""
    for name in VENDOR_FILES:
        _fetch(f'{CM}/{name}', VENDOR / name)
    _fetch(MERMAID, VENDOR / 'mermaid.min.js')
    for base, name in ((XTERM, 'xterm.js'), (XTERM, 'css/xterm.css'), (XTERM_FIT, 'lib/addon-fit.js'), (XTERM_CANVAS, 'lib/addon-canvas.js')):
        _fetch(f'{base}/{name}', VENDOR / name)
    for package in FONTS:
        pkg, weights = package.split(':')
        short = pkg.split('@')[0]
        _fetch(f'{FONTSOURCE}/{pkg}/LICENSE', VENDOR / 'fonts' / f'LICENSE-{short}.txt')
        for weight in weights.split(','):
            _fetch(f'{FONTSOURCE}/{pkg}/files/{short}-latin-{weight}-normal.woff2', VENDOR / 'fonts' / f'{short}-{weight}.woff2')
    for package, name in LICENSES.items():
        _fetch(f'https://cdn.jsdelivr.net/npm/{package}', VENDOR / 'licenses' / name)
    base = f'https://cdn.jsdelivr.net/gh/fredericorecsky/ludricrous-transport-phone-design@{lgp7_ref}/dist'
    for name in LGP7_FILES:
        _fetch(f'{base}/{name}', VENDOR / 'lgp7' / name)
    total = _rehash()
    print(f'Vendored into {VENDOR.relative_to(PROJECT)} (LGP7 {lgp7_ref}); checksums in SHA256SUMS ({total} files)')


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog='python -m editor.vendor', description='Fetch the vendored files and record their checksums, or check them.')
    parser.add_argument('--check', action='store_true', help='verify static/vendor against SHA256SUMS; exit 1 on any mismatch')
    parser.add_argument('--lgp7', metavar='TAG', default=LGP7_REF, help=f'the LGP7 design tag to fetch (default {LGP7_REF})')
    args = parser.parse_args(argv)
    if args.check:
        bad = check()
        if bad:
            print(f'{len(bad)} vendored files do not match SHA256SUMS: {", ".join(bad[:5])}', file=sys.stderr)
            return 1
        print(f'All vendored files match SHA256SUMS ({len(SUMS.read_text().splitlines())} files)')
        return 0
    fetch(args.lgp7)
    return 0


if __name__ == '__main__':
    sys.exit(main())
