import os
import tempfile
import unittest
from pathlib import Path

from editor import api
from editor.api import Context
from editor.diff import side_by_side
from editor.files import NotText, VersionConflict, create_folder, create_text, delete_path, read_text, version_of, write_text
from editor.paths import PathRefused
from editor.settings import Settings
from editor.worktrees import Worktrees


class FilesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / 'a.py'
        self.path.write_text('x = 1\r\n', newline='')

    def tearDown(self):
        self.tmp.cleanup()

    def test_reads_text_with_its_line_ending_and_version(self):
        file = read_text(self.path, 1000)
        self.assertEqual((file['text'], file['newline'], file['version']), ('x = 1\r\n', '\r\n', version_of(self.path)))

    def test_refuses_binary_and_large_files(self):
        self.path.write_bytes(b'\x00\x01')
        with self.assertRaises(NotText):
            read_text(self.path, 1000)
        self.path.write_text('x' * 20)
        with self.assertRaises(NotText):
            read_text(self.path, 10)

    def test_writes_only_the_version_it_read(self):
        version = read_text(self.path, 1000)['version']
        write_text(self.path, 'x = 2\r\n', version)
        self.assertEqual(self.path.read_bytes(), b'x = 2\r\n')
        with self.assertRaises(VersionConflict):
            write_text(self.path, 'x = 3\n', version)

    def test_never_creates_a_file(self):
        with self.assertRaises(FileNotFoundError):
            write_text(self.path.with_name('new.py'), 'x', 'any')

    def test_creates_a_new_file_with_its_folders_but_never_overwrites(self):
        new = self.path.parent / 'deep' / 'er' / 'new.py'
        create_text(new, 'y = 1\n')
        self.assertEqual(new.read_text(), 'y = 1\n')
        with self.assertRaises(FileExistsError):
            create_text(self.path, 'gone')
        self.assertEqual(self.path.read_bytes(), b'x = 1\r\n')


class FolderTest(unittest.TestCase):
    def test_creates_a_folder_with_its_parents_but_never_one_that_exists(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / 'a' / 'b'
            create_folder(folder)
            self.assertTrue(folder.is_dir())
            with self.assertRaises(FileExistsError):
                create_folder(folder)


class DeleteTest(unittest.TestCase):
    def test_files_links_and_folders_only_when_recursive_never_the_worktree(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / 'd' / 'e').mkdir(parents=True)
            (base / 'd' / 'e' / 'f.txt').write_text('f')
            (base / 'keep.txt').write_text('k')
            (base / 'link').symlink_to(base / 'keep.txt')
            self.assertFalse(delete_path(base, base / 'link', False))
            self.assertTrue((base / 'keep.txt').exists())
            with self.assertRaises(ValueError):
                delete_path(base, base / 'd', False)
            self.assertTrue(delete_path(base, base / 'd', True))
            self.assertFalse((base / 'd').exists())
            with self.assertRaises(PathRefused):
                delete_path(base, base, True)


class DiffTest(unittest.TestCase):
    def test_pairs_changes_and_folds_long_unchanged_stretches(self):
        old = '\n'.join(f'line {n}' for n in range(20))
        new = old.replace('line 10', 'line ten')
        rows = side_by_side(old, new)
        kinds = [row['kind'] for row in rows]
        self.assertEqual(kinds, ['fold'] + ['same'] * 3 + ['replace'] + ['same'] * 3 + ['fold'])
        changed = rows[4]
        self.assertEqual((changed['left_no'], changed['left'], changed['right']), (11, 'line 10', 'line ten'))

    def test_a_new_file_is_all_inserts(self):
        self.assertEqual([row['kind'] for row in side_by_side('', 'a\nb')], ['insert', 'insert'])

    def test_unchanged_lines_after_inserted_ones_keep_both_sides(self):
        rows = side_by_side('a\nb', 'x\ny\nz\na\nb')
        same = [(row['left_no'], row['left'], row['right_no'], row['right']) for row in rows if row['kind'] == 'same']
        self.assertEqual(same, [(1, 'a', 4, 'a'), (2, 'b', 5, 'b')])


class DiffApiTest(unittest.TestCase):
    """GET /api/diff and /api/blame: the rows/lines as before, plus the language and both sides' full text (the
    page highlights with them), the texts omitted over the size cap."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        repo = root / 'main'
        repo.mkdir()
        (repo / 'a.py').write_text('def f():\n    return 1\n')
        os.system(f'git -C {repo} init -q -b main && git -C {repo} add a.py '
                  f'&& git -C {repo} -c user.email=t@t -c user.name=t commit -qm init')
        (repo / 'a.py').write_text('def f():\n    return 2\n')
        self.root = root
        self.ctx = Context(settings=Settings(root=root, max_depth=1, exclude=frozenset(), directories=(),
                                             port=8765, max_text_bytes=10000),
                           worktrees=Worktrees(root, 1, frozenset()), session=None, mcp_token='t')

    def tearDown(self):
        self.tmp.cleanup()

    def test_diff_carries_both_texts_language_and_rows(self):
        answer = api.get_diff(self.ctx, {'w': 'main', 'path': 'a.py'})
        self.assertEqual(answer['language'], 'python')
        self.assertEqual(answer['old'], 'def f():\n    return 1\n')
        self.assertEqual(answer['new'], 'def f():\n    return 2\n')
        self.assertTrue(any(row['kind'] == 'replace' and row['left_no'] == 2 and row['right_no'] == 2
                            for row in answer['rows']))

    def test_diff_omits_the_texts_over_the_size_cap_but_keeps_rows_and_language(self):
        ctx = Context(settings=Settings(root=self.root, max_depth=1, exclude=frozenset(), directories=(),
                                        port=8765, max_text_bytes=10),
                      worktrees=self.ctx.worktrees, session=None, mcp_token='t')
        answer = api.get_diff(ctx, {'w': 'main', 'path': 'a.py'})
        self.assertNotIn('old', answer)
        self.assertNotIn('new', answer)
        self.assertEqual(answer['language'], 'python')
        self.assertTrue(answer['rows'])

    def test_blame_carries_the_language(self):
        answer = api.get_blame(self.ctx, {'w': 'main', 'path': 'a.py'})
        self.assertEqual(answer['language'], 'python')
        self.assertEqual([entry['line'] for entry in answer['lines']], [1, 2])
        self.assertIsNotNone(answer['lines'][0]['hash'])   # committed
        self.assertIsNone(answer['lines'][-1]['hash'])     # the uncommitted change


if __name__ == '__main__':
    unittest.main()
