import subprocess
import tempfile
import unittest
from pathlib import Path

from editor import api
from editor.api import Context
from editor.session import Session
from editor.settings import Settings
from editor.worktrees import Worktrees

MD = """# Title

Some **bold** and `code` words here.

- first item
- second item

Last paragraph.
"""


class NoteAnchorTest(unittest.TestCase):
    """A note with a quote but no lines (a Markdown preview's selection) is anchored to the file's lines."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name).resolve()
        repo = root / 'main'
        repo.mkdir()
        subprocess.run(['git', 'init', '-q', str(repo)], check=True)
        (repo / 'doc.md').write_text(MD)
        settings = Settings(root=root, max_depth=1, exclude=frozenset(), directories=(), port=8765, max_text_bytes=10000)
        self.ctx = Context(settings=settings, worktrees=Worktrees(root, 1, frozenset()), session=Session(), mcp_token='t')

    def tearDown(self):
        self.tmp.cleanup()

    def leave(self, **body):
        base = {'worktree': 'main', 'path': 'doc.md', 'from_line': None, 'to_line': None, 'quote': None, 'text': 'note text'}
        note_id = api.put_note(self.ctx, {}, {**base, **body})['id']
        return self.ctx.session.full_note(note_id)

    def test_a_quote_without_lines_is_anchored_to_its_line(self):
        # as the preview renders it: **bold** and `code` read "bold" and "code"
        note = self.leave(quote='bold and code words here')
        self.assertEqual((note['from_line'], note['to_line']), (3, 3))
        self.assertEqual(note['quote'], 'bold and code words here')

    def test_a_selection_spanning_blocks_anchors_from_its_first_to_its_last_line(self):
        note = self.leave(quote='bold and code words here.\nfirst item\nsecond item')
        self.assertEqual((note['from_line'], note['to_line']), (3, 6))

    def test_a_quote_nothing_matches_stays_lineless(self):
        note = self.leave(quote='words that appear nowhere zzz')
        self.assertIsNone(note['from_line'])
        self.assertIsNone(note['to_line'])
        self.assertEqual(note['quote'], 'words that appear nowhere zzz')

    def test_given_lines_are_kept_as_they_are(self):
        note = self.leave(from_line=5, to_line=6, quote='whatever')
        self.assertEqual((note['from_line'], note['to_line']), (5, 6))

    def test_a_context_note_is_never_anchored(self):
        note = self.leave(quote='bold and code words here', type='context')
        self.assertIsNone(note['from_line'])


if __name__ == '__main__':
    unittest.main()
