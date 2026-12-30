"""A Markdown file as an HTML page for the preview frame.

The frame is sandboxed without an origin, so the browser marks its own requests cross-site and the server refuses
them, except GET /raw (a top-level visit reaches it too): images load from there. Scripts run only with the page's
nonce: the link script always, Mermaid
only when the file has a ```mermaid block. Links to files in the worktree carry `data-path` for the link script;
links that leave the worktree (web links, paths above it) lose their href. Images inside the worktree point at
their `/raw` URL (the frame's CSP allows `img-src` from this origin and data:), so opening one in a new tab shows
the image, not a base64 blob; images outside the worktree and non-images lose their src, kept as the hover title.
Headings get ids, so #anchors work. Every code block gets a copy button (div.codeblock > button.copy), wired by
the page's copy script; a text selection gets a small "note" button, wired by the page's note script, which asks
the editor (over postMessage) to leave an LLM note with the selection as its quote.
Front matter (a leading block between `---` lines) is shown as a key/value table above the text, read line by line,
not as YAML: an indented or list line belongs to the key above it and is shown as written.
"""

import functools
import html
import mimetypes
import posixpath
import re
import secrets
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit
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
<body{class_attr}><main>{body}</main>
<script nonce="{nonce}">{links_js}</script><script nonce="{nonce}">{copy_js}</script><script nonce="{nonce}">{note_js}</script>{mermaid}</body></html>"""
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


class _WorktreeImages(Treeprocessor):
    """Images inside the worktree point at their /raw URL (the sandboxed frame may load images from this origin);
    opening one in a new tab then shows the image, not a base64 blob. Images outside the worktree and non-images
    lose their src, kept as the hover title. Without a root (render_page called directly) images are left as
    written."""

    def __init__(self, md: markdown.Markdown, folder: str, root: Path | None, worktree: str | None):
        super().__init__(md)
        self.folder = folder
        self.root = root
        self.worktree = worktree

    def _drop(self, img: Element) -> None:
        img.set('title', img.attrib.pop('src', ''))
        img.set('class', 'outside')

    def run(self, root_el: Element) -> None:
        if self.root is None or self.worktree is None:
            return
        base = self.root.resolve()
        for img in root_el.iter('img'):
            src = img.get('src', '')
            if not src or src.startswith('data:'):
                continue
            parts = urlsplit(src)
            if parts.scheme or parts.netloc:
                self._drop(img)
                continue
            target = posixpath.normpath(posixpath.join(self.folder, unquote(parts.path)))
            if target == '..' or target.startswith('../'):
                self._drop(img)
                continue
            file = self.root / Path(target)
            try:
                file.resolve().relative_to(base)
            except (ValueError, OSError):
                self._drop(img)
                continue
            mime = mimetypes.guess_type(file.name)[0]
            if not mime or not mime.startswith('image/'):
                self._drop(img)
                continue
            img.set('src', f'/raw?w={quote(self.worktree)}&path={quote(target)}')


PRE_BLOCK = re.compile(r'<pre\b[^>]*>.*?</pre>', re.DOTALL)


def _wrap_code_blocks(body: str) -> str:
    """Every block of code (a <pre>, fenced or indented — fenced ones only appear in the final HTML, stashed by the
    fenced_code extension, so this runs on the HTML, not the tree) gets a copy button: a div.codeblock around it
    with a button.copy in front, for the page's own copy script (the preview frame's, or the editor's doc pages).
    Mermaid blocks are left alone: they render as diagrams, their source is gone by then."""
    def wrap(match: re.Match) -> str:
        block = match.group(0)
        if MERMAID_MARK in block:
            return block
        return f'<div class="codeblock"><button type="button" class="copy" title="Copy the code">copy</button>{block}</div>'
    return PRE_BLOCK.sub(wrap, body)


class _WorktreeLinksExtension(Extension):
    def __init__(self, folder: str, root: Path | None = None, worktree: str | None = None):
        super().__init__()
        self.folder = folder
        self.root = root
        self.worktree = worktree

    def extendMarkdown(self, md: markdown.Markdown) -> None:  # noqa: N802 - markdown's API
        md.treeprocessors.register(_WorktreeLinks(md, self.folder), 'worktree_links', 5)
        md.treeprocessors.register(_WorktreeImages(md, self.folder, self.root, self.worktree), 'worktree_images', 4)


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
    md = markdown.Markdown(extensions=['fenced_code', 'tables', 'sane_lists', 'toc', 'attr_list', _WorktreeLinksExtension(posixpath.dirname(relative))])
    md.preprocessors.deregister('html_block')
    md.inlinePatterns.deregister('html')
    return _wrap_code_blocks(md.convert(text))


def render_page(text: str, relative: str, root: Path | None = None, worktree: str | None = None, full: bool = False) -> Page:
    """The whole preview page for the file at `relative` (inside its worktree). `root` is the worktree's folder on
    disk and `worktree` its name, used to point local images at their /raw URL; without them, image srcs are left
    as written. full: the preview fills its whole tab (not split with the editor) — body gets class "full" and the
    content uses all the width (no 46rem cap)."""
    folder = posixpath.dirname(relative)
    front_matter, text = _front_matter(text)
    body = front_matter + _wrap_code_blocks(markdown.markdown(
        text, extensions=['fenced_code', 'tables', 'sane_lists', 'toc', 'attr_list', _WorktreeLinksExtension(folder, root, worktree)]
    ))
    nonce = secrets.token_urlsafe(16)
    mermaid = ''
    if MERMAID_MARK in body:
        mermaid = MERMAID.format(nonce=nonce, mermaid_js=_static('vendor/mermaid.min.js'), start_js=_static('preview/mermaid-start.js'))
    page = PAGE.format(
        title=html.escape(posixpath.basename(relative)),
        css=_static('preview/preview.css'),
        class_attr=' class="full"' if full else '',
        body=body,
        nonce=nonce,
        links_js=_static('preview/links.js'),
        copy_js=_static('preview/copy.js'),
        note_js=_static('preview/note.js'),
        mermaid=mermaid,
    )
    return Page(html=page, nonce=nonce)
