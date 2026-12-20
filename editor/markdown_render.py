"""A Markdown file as an HTML page for the preview frame.

The frame is sandboxed without an origin, so the browser marks its own requests cross-site and the server refuses
them: everything the page needs is inline. Scripts run only with the page's nonce: the link script always, Mermaid
only when the file has a ```mermaid block. Links to files in the worktree carry `data-path` for the link script;
links that leave the worktree (web links, paths above it) lose their href. Headings get ids, so #anchors work.
Front matter (a leading block between `---` lines) is shown as a key/value table above the text, read line by line,
not as YAML: an indented or list line belongs to the key above it and is shown as written.
"""

import functools
import html
import posixpath
import re
import secrets
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote, urlsplit
from xml.etree.ElementTree import Element

import markdown
from markdown.extensions import Extension
from markdown.treeprocessors import Treeprocessor

STATIC_DIR = Path(__file__).resolve().parent.parent / 'static'
MERMAID_MARK = 'class="language-mermaid"'
FRONT_MATTER = re.compile(r'\A---[ \t]*\r?\n(.*?)^---[ \t]*(?:\r?\n|\Z)', re.DOTALL | re.MULTILINE)

PAGE = """<!doctype html>
<html><head><meta charset="utf-8"><title>{title}</title>
<style>{css}</style></head>
<body><main>{body}</main>
<script nonce="{nonce}">{links_js}</script>{mermaid}</body></html>"""
MERMAID = '<script nonce="{nonce}">{mermaid_js}</script><script nonce="{nonce}">{start_js}</script>'


@dataclass(frozen=True)
class Page:
    html: str
    nonce: str  # the server puts it in the page's Content-Security-Policy


@functools.cache
def _static(relative: str) -> str:
    text = (STATIC_DIR / relative).read_text(encoding='utf-8')
    if '</script' in text.lower():
        raise ValueError(f'{relative} cannot be inlined: it contains </script')
    return text


def _drop_link(link: Element) -> None:
    link.set('title', link.attrib.pop('href', ''))
    link.set('class', 'outside')


class _WorktreeLinks(Treeprocessor):
    def __init__(self, md: markdown.Markdown, folder: str):
        super().__init__(md)
        self.folder = folder

    def run(self, root: Element) -> None:
        for link in root.iter('a'):
            href = link.get('href', '')
            if href.startswith('#'):
                continue
            parts = urlsplit(href)
            if parts.scheme or parts.netloc or not parts.path:
                _drop_link(link)
                continue
            target = posixpath.normpath(posixpath.join(self.folder, unquote(parts.path)))
            if target == '..' or target.startswith('../'):
                _drop_link(link)
                continue
            link.set('data-path', target)


class _WorktreeLinksExtension(Extension):
    def __init__(self, folder: str):
        super().__init__()
        self.folder = folder

    def extendMarkdown(self, md: markdown.Markdown) -> None:  # noqa: N802 - markdown's API
        md.treeprocessors.register(_WorktreeLinks(md, self.folder), 'worktree_links', 5)


def _front_matter(text: str) -> tuple[str, str]:
    """The front matter as an HTML table (empty when there is none) and the text after it."""
    match = FRONT_MATTER.match(text)
    if not match:
        return '', text
    rows: list[list[str]] = []
    for line in match.group(1).splitlines():
        key, colon, value = line.partition(':')
        if colon and line[:1] not in ' \t-#' and key.strip():
            rows.append([key.strip(), value.strip()])
        elif rows:
            rows[-1][1] = f'{rows[-1][1]}\n{line}'.strip('\n')
        elif line.strip():
            rows.append(['', line])
    cells = ''.join(f'<tr><th>{html.escape(key)}</th><td>{html.escape(value)}</td></tr>' for key, value in rows)
    table = f'<table class="front-matter"><tbody>{cells}</tbody></table>' if rows else ''
    return table, text[match.end():]


def render_doc(text: str, relative: str) -> str:
    """One of the editor's own documents as an HTML fragment for the page itself (not a sandboxed frame): raw HTML in
    the Markdown is not passed through, so the fragment holds only what Markdown makes. Links to other files carry
    data-path (from the project's root); links outside it are plain text."""
    md = markdown.Markdown(extensions=['fenced_code', 'tables', 'sane_lists', 'toc', _WorktreeLinksExtension(posixpath.dirname(relative))])
    md.preprocessors.deregister('html_block')
    md.inlinePatterns.deregister('html')
    return md.convert(text)


def render_page(text: str, relative: str) -> Page:
    """The whole preview page for the file at `relative` (inside its worktree)."""
    folder = posixpath.dirname(relative)
    front_matter, text = _front_matter(text)
    body = front_matter + markdown.markdown(
        text, extensions=['fenced_code', 'tables', 'sane_lists', 'toc', _WorktreeLinksExtension(folder)]
    )
    nonce = secrets.token_urlsafe(16)
    mermaid = ''
    if MERMAID_MARK in body:
        mermaid = MERMAID.format(nonce=nonce, mermaid_js=_static('vendor/mermaid.min.js'), start_js=_static('preview/mermaid-start.js'))
    page = PAGE.format(
        title=html.escape(posixpath.basename(relative)),
        css=_static('preview/preview.css'),
        body=body,
        nonce=nonce,
        links_js=_static('preview/links.js'),
        mermaid=mermaid,
    )
    return Page(html=page, nonce=nonce)
