import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from editor.paths import PathRefused, resolve_in, worktree_dir, worktree_name_of
from editor.worktrees import Worktrees, find_worktrees


class WorktreesAndPathsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        for name in ('main', 'infrastructure/branch_a'):
            (self.root / name).mkdir(parents=True)
            subprocess.run(['git', 'init', '-q', str(self.root / name)], check=True)
        (self.root / 'not_a_repo').mkdir()
        (self.root / 'main' / 'file.txt').write_text('hello')
        (self.root / 'secret.txt').write_text('outside')
        os.symlink(self.root / 'secret.txt', self.root / 'main' / 'link.txt')
        (self.root / 'sensitive' / 'keys').mkdir(parents=True)
        subprocess.run(['git', 'init', '-q', str(self.root / 'sensitive' / 'keys')], check=True)
        (self.root / 'a' / 'b' / 'c' / 'deep').mkdir(parents=True)
        subprocess.run(['git', 'init', '-q', str(self.root / 'a' / 'b' / 'c' / 'deep')], check=True)
        (self.root / 'inbox').mkdir()
        os.symlink(self.root / 'not_a_repo', self.root / 'linked')
        directories = ('inbox', 'missing', 'linked', 'sensitive', '..', 'main')
        self.worktrees = Worktrees(self.root, max_depth=2, exclude=frozenset({'sensitive'}), directories=directories)

    def tearDown(self):
        self.tmp.cleanup()

    def test_finds_checkouts_up_to_max_depth_and_skips_excluded_folders(self):
        self.assertEqual(self.worktrees.names, ['infrastructure/branch_a', 'main', 'inbox'])
        self.assertEqual(self.worktrees.directories, {'inbox'})
        deeper = Worktrees(self.root, max_depth=4, exclude=frozenset({'sensitive'}))
        self.assertEqual(deeper.names, ['a/b/c/deep', 'infrastructure/branch_a', 'main'])

    def test_refuses_a_worktree_the_root_does_not_list(self):
        for name in ('not_a_repo', '..', '/etc', 'main/../not_a_repo'):
            with self.assertRaises(PathRefused):
                worktree_dir(self.worktrees, name)

    def test_worktree_name_of_takes_a_name_or_an_absolute_path(self):
        self.assertEqual(worktree_name_of(self.worktrees, 'main'), 'main')
        self.assertEqual(worktree_name_of(self.worktrees, str(self.root / 'main')), 'main')
        self.assertEqual(worktree_name_of(self.worktrees, str(self.root / 'infrastructure' / 'branch_a')), 'infrastructure/branch_a')
        self.assertIsNone(worktree_name_of(self.worktrees, ''))
        self.assertIsNone(worktree_name_of(self.worktrees, 'nope'))
        self.assertIsNone(worktree_name_of(self.worktrees, str(self.root / 'not_a_repo')))

    def test_resolves_inside_the_worktree(self):
        base = worktree_dir(self.worktrees, 'main')
        self.assertEqual(resolve_in(base, 'file.txt'), base / 'file.txt')
        self.assertEqual(resolve_in(base, ''), base)

    def test_refuses_leaving_the_worktree(self):
        base = worktree_dir(self.worktrees, 'main')
        for relative in ('../secret.txt', '/etc/passwd', 'link.txt', 'a/../../secret.txt', 'x\x00y'):
            with self.assertRaises(PathRefused):
                resolve_in(base, relative)

    def test_refuses_git_internals(self):
        base = worktree_dir(self.worktrees, 'main')
        for relative in ('.git', '.git/config', 'sub/../.git/HEAD'):
            with self.assertRaises(PathRefused):
                resolve_in(base, relative)


class LinkedWorktreesTest(unittest.TestCase):
    def test_git_worktrees_are_found_however_deep(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            main = root / 'work' / 'main'
            main.mkdir(parents=True)
            run = lambda *args: subprocess.run(['git', '-C', str(main), *args], check=True, capture_output=True)  # noqa: E731
            run('init', '-q', '-b', 'main')
            run('-c', 'user.name=t', '-c', 'user.email=t@example.com', 'commit', '-q', '--allow-empty', '-m', 'first')
            run('worktree', 'add', '-q', '-b', 'feature/x', str(root / 'work' / 'feature' / 'deep' / 'x'))
            run('worktree', 'add', '-q', '-b', 'outside', str(Path(folder).parent / f'{root.name}-outside'))
            self.addCleanup(shutil.rmtree, Path(folder).parent / f'{root.name}-outside', True)
            self.assertEqual(find_worktrees(root, 2, frozenset()), ['work/feature/deep/x', 'work/main'])

if __name__ == '__main__':
    unittest.main()
