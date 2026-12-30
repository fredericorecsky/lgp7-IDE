import unittest

from editor.api import DOCS, get_doc
from pathlib import Path

from editor.markdown_render import render_doc, render_page

FIXTURE = Path(__file__).resolve().parent / 'fixtures' / 'preview-check.md'


class MarkdownRenderTest(unittest.TestCase):
    def test_worktree_links_carry_their_path_and_others_lose_their_href(self):
        text = '[a](other.md) [b](../up/x.md#part) [c](https://example.com) [d](../../out.md) [e](#here)\n\n## Here'
        page = render_page(text, 'docs/guide.md').html
        self.assertIn('data-path="docs/other.md"', page)
        self.assertIn('data-path="up/x.md"', page)
        self.assertNotIn('href="https://example.com"', page)
        self.assertNotIn('data-path="../out.md"', page)
        self.assertIn('href="#here"', page)
        self.assertIn('id="here"', page)

    def test_scripts_carry_the_nonce_and_mermaid_comes_only_with_a_diagram(self):
        plain = render_page('# Title', 'a.md')
        self.assertIn(f'<script nonce="{plain.nonce}">', plain.html)
        self.assertNotIn('mermaid.initialize', plain.html)
        diagram = render_page('```mermaid\ngraph TD; A-->B\n```', 'a.md')
        self.assertIn('mermaid.initialize', diagram.html)
        self.assertNotEqual(plain.nonce, diagram.nonce)

    def test_the_page_inlines_the_selection_note_script_with_the_nonce(self):
        page = render_page('# Title\n\ntext\n', 'a.md')
        self.assertEqual(page.html.count(f'<script nonce="{page.nonce}">'), 3)  # links, copy, note
        self.assertIn("postMessage({ type: 'note', text }, '*')", page.html)
        self.assertIn('note-fab', page.html)  # the floating button's class, styled in the inlined preview.css

    def test_front_matter_is_a_table_and_not_markdown(self):
        text = '---\nstate: waiting\ntags:\n  - a\n  - b\ntitle: <x>\n---\n\n# Body\n'
        page = render_page(text, 'a.md').html
        self.assertIn('<tr><th>state</th><td>waiting</td></tr>', page)
        self.assertIn('<tr><th>tags</th><td>  - a\n  - b</td></tr>', page)
        self.assertIn('<td>&lt;x&gt;</td>', page)
        self.assertNotIn('<hr', page)
        self.assertIn('id="body"', page)
        self.assertNotIn('class="front-matter"', render_page('# No front matter\n\n---\n', 'a.md').html)

    def test_every_code_block_gets_a_copy_button_and_the_page_the_copy_script(self):
        text = '# T\n\n```sh\nmake test\n```\n\ntext with `inline` code\n\n    indented block\n\n```mermaid\ngraph TD; A-->B\n```\n'
        page = render_page(text, 'a.md')
        self.assertEqual(page.html.count('<div class="codeblock">'), 2)  # fenced + indented, not the inline code or the mermaid block
        self.assertEqual(page.html.count('class="copy"'), 2)
        self.assertIn('execCommand', page.html)  # the inlined copy script, nonce'd
        self.assertIn(f'nonce="{page.nonce}"', page.html)
        fragment = render_doc(text, 'docs/a.md')
        self.assertEqual(fragment.count('<div class="codeblock">'), 2)  # the editor's own doc pages get the buttons too
        self.assertNotIn('<script', fragment)

    def test_the_editors_documents_render_for_the_page_without_raw_html(self):
        page = get_doc(None, {'name': 'help'})['html']
        self.assertIn('id="menus"', page)
        self.assertIn('href="#llm-notes"', page)
        for name in DOCS:
            self.assertTrue(get_doc(None, {'name': name})['html'].startswith('<'))
        self.assertNotIn('<script', render_doc('<script>alert(1)</script>\n\nText <b>x</b>.', 'a.md'))
        with self.assertRaises(FileNotFoundError):
            get_doc(None, {'name': '../settings.user'})


    def test_the_preview_check_page(self):
        page = render_page(FIXTURE.read_text(encoding='utf-8'), 'tests/fixtures/preview-check.md')
        self.assertIn('mermaid.initialize', page.html)
        self.assertGreaterEqual(page.html.count('class="language-mermaid"'), 3)
        for target in ('README.md', 'GUIDELINES.md', 'editor/server.py'):
            self.assertIn(f'data-path="{target}"', page.html)
        self.assertNotIn('href="https://mermaid.js.org"', page.html)
        # Leaving the worktree: plain text, the target only as a hover title (no href, no data-path).
        self.assertIn('<a class="outside" title="../../../../outside.md">outside</a>', page.html)
        self.assertIn('id="flowchart"', page.html)

    def test_images_inside_the_worktree_point_at_their_raw_url(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / 'walkthrough').mkdir()
            (root / 'walkthrough' / 'shot.png').write_bytes(b'\x89PNG\r\n\x1a\n')
            (root / 'note.txt').write_text('not an image')
            text = ('![ok](walkthrough/shot.png) ![up](../out.png) ![web](https://x/y.png) '
                    '![notimg](note.txt) ![data](data:image/gif;base64,R0lGODlhAQABAAAAACw=)')
            page = render_page(text, 'walkthrough.md', root=root, worktree='demo').html
            self.assertIn('src="/raw?w=demo&amp;path=walkthrough/shot.png"', page)
            for dropped in ('../out.png', 'https://x/y.png', 'note.txt'):
                self.assertNotIn(f'src="{dropped}"', page)
                self.assertIn(f'title="{dropped}"', page)
            self.assertIn('src="data:image/gif;base64,R0lGODlhAQABAAAAACw="', page)  # data: URIs pass through
            # without a root, srcs are left as written
            plain = render_page('![x](walkthrough/shot.png)', 'walkthrough.md').html
            self.assertIn('src="walkthrough/shot.png"', plain)

if __name__ == '__main__':
    unittest.main()
