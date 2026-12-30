import subprocess
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from editor import git


class GitTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name)
        run = lambda *args: subprocess.run(['git', '-C', str(self.repo), *args], check=True, capture_output=True)  # noqa: E731
        run('init', '-q', '-b', 'main')
        (self.repo / 'dir').mkdir()
        (self.repo / 'dir' / 'kept.txt').write_text('one\n')
        (self.repo / 'gone.txt').write_text('bye\n')
        run('add', '.')
        run('-c', 'user.name=t', '-c', 'user.email=t@example.com', 'commit', '-qm', 'first')
        (self.repo / 'dir' / 'kept.txt').write_text('two\n')
        (self.repo / 'gone.txt').unlink()
        (self.repo / 'new file.txt').write_text('new\n')

    def tearDown(self):
        self.tmp.cleanup()

    def test_branch_and_changes(self):
        self.assertEqual(git.branch(self.repo), 'main')
        changes = {change['path']: change['code'] for change in git.changes(self.repo)}
        self.assertEqual(changes, {'dir/kept.txt': ' M', 'gone.txt': ' D', 'new file.txt': '??'})

    def test_head_version_of_a_nested_file_and_of_a_new_one(self):
        self.assertEqual(git.head_version(self.repo, 'dir/kept.txt'), b'one\n')
        self.assertIsNone(git.head_version(self.repo, 'new file.txt'))

    def test_stage_a_changed_a_deleted_and_a_new_file(self):
        for path in ('dir/kept.txt', 'gone.txt', 'new file.txt'):
            git.stage(self.repo, path)
        changes = {change['path']: change['code'] for change in git.changes(self.repo)}
        self.assertEqual(changes, {'dir/kept.txt': 'M ', 'gone.txt': 'D ', 'new file.txt': 'A '})

    def test_commit_takes_what_is_staged_and_refuses_an_empty_message(self):
        git.stage(self.repo, 'dir/kept.txt')
        with self.assertRaises(git.GitError):
            git.commit(self.repo, '  ')
        identity = {'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@example.com', 'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@example.com'}
        with unittest.mock.patch.dict(git.GIT_ENV, identity):
            short = git.commit(self.repo, 'Change kept\n')
        self.assertTrue(short)
        self.assertEqual(git.head_version(self.repo, 'dir/kept.txt'), b'two\n')
        changes = {change['path']: change['code'] for change in git.changes(self.repo)}
        self.assertEqual(changes, {'gone.txt': ' D', 'new file.txt': '??'})

    def test_stage_tracked_takes_edits_and_removals_but_not_new_files(self):
        git.stage_tracked(self.repo)
        changes = {change['path']: change['code'] for change in git.changes(self.repo)}
        self.assertEqual(changes, {'dir/kept.txt': 'M ', 'gone.txt': 'D ', 'new file.txt': '??'})

    def test_recent_commits_and_no_upstream(self):
        self.assertEqual([commit['subject'] for commit in git.recent_commits(self.repo)], ['first'])
        self.assertIsNone(git.upstream(self.repo))

    def test_identity_reads_author_and_committer_from_the_environment(self):
        identity = {'GIT_AUTHOR_NAME': 'a', 'GIT_AUTHOR_EMAIL': 'a@x', 'GIT_COMMITTER_NAME': 'c', 'GIT_COMMITTER_EMAIL': 'c@x'}
        with unittest.mock.patch.dict(git.GIT_ENV, identity):
            self.assertEqual(
                git.identity(self.repo),
                {'author': {'name': 'a', 'email': 'a@x'}, 'committer': {'name': 'c', 'email': 'c@x'}},
            )

    def test_upstream_ahead_and_behind(self):
        other = tempfile.TemporaryDirectory()
        self.addCleanup(other.cleanup)
        clone = Path(other.name) / 'clone'
        subprocess.run(['git', 'clone', '-q', str(self.repo), str(clone)], check=True, capture_output=True)
        (clone / 'x.txt').write_text('x\n')
        subprocess.run(['git', '-C', str(clone), 'add', 'x.txt'], check=True)
        subprocess.run(['git', '-C', str(clone), '-c', 'user.name=t', '-c', 'user.email=t@example.com', 'commit', '-qm', 'x'], check=True)
        self.assertEqual(git.upstream(clone), {'name': 'origin/main', 'ahead': 1, 'behind': 0})

    def test_revert_and_stash_one_file(self):
        git.revert(self.repo, 'dir/kept.txt')
        self.assertEqual((self.repo / 'dir' / 'kept.txt').read_text(), 'one\n')
        with self.assertRaises(git.GitError):
            git.revert(self.repo, 'new file.txt')
        self.assertEqual(git.stash(self.repo, 'gone.txt'), 'editor: gone.txt')
        self.assertTrue((self.repo / 'gone.txt').exists())
        changes = {change['path'] for change in git.changes(self.repo)}
        self.assertEqual(changes, {'new file.txt'})

    def test_rm_ignore_and_mv_one_file(self):
        run = lambda *args: subprocess.run(['git', '-C', str(self.repo), *args], check=True, capture_output=True)  # noqa: E731
        # rm: a tracked file leaves the index and the disk; an untracked one is just unlinked
        git.rm(self.repo, 'dir/kept.txt')
        self.assertFalse((self.repo / 'dir' / 'kept.txt').exists())
        self.assertNotIn('dir/kept.txt', run('ls-files').stdout.decode())
        git.rm(self.repo, 'new file.txt')
        self.assertFalse((self.repo / 'new file.txt').exists())
        # ignore: appended once, as /path; a second call adds nothing
        self.assertTrue(git.ignore(self.repo, 'new file.txt'))
        self.assertFalse(git.ignore(self.repo, 'new file.txt'))
        self.assertIn('/new file.txt', (self.repo / '.gitignore').read_text().splitlines())
        run('check-ignore', '-q', '--', 'new file.txt')  # exits 0 only when the path is ignored
        # mv: untracked file moves on disk only; a tracked one moves in the index too
        (self.repo / 'untracked.txt').write_text('u\n')
        git.mv(self.repo, 'untracked.txt', 'dir/moved.txt')
        self.assertTrue((self.repo / 'dir' / 'moved.txt').exists())
        (self.repo / 'tracked.txt').write_text('t\n')
        run('add', 'tracked.txt')
        git.mv(self.repo, 'tracked.txt', 'dir/tracked.txt')
        self.assertIn('dir/tracked.txt', run('ls-files').stdout.decode())
        self.assertTrue((self.repo / 'dir' / 'tracked.txt').exists())

    def test_a_repository_without_commits(self):
        empty = Path(self.tmp.name) / 'empty'
        subprocess.run(['git', 'init', '-q', '-b', 'trunk', str(empty)], check=True)
        (empty / 'a.txt').write_text('a\n')
        self.assertEqual(git.branch(empty), 'trunk')
        self.assertIsNone(git.head_version(empty, 'a.txt'))
        self.assertEqual((git.recent_commits(empty), git.upstream(empty)), ([], None))
        self.assertEqual(git.changes(empty), [{'code': '??', 'path': 'a.txt'}])

    def test_blame_marks_lines_not_committed_yet(self):
        (self.repo / 'dir' / 'kept.txt').write_text('one\ntwo\n')
        subprocess.run(['git', '-C', str(self.repo), 'checkout', '-q', '--', 'dir/kept.txt'], check=True)
        (self.repo / 'dir' / 'kept.txt').write_text('one\nnew\n')
        lines = git.blame(self.repo, 'dir/kept.txt')
        self.assertEqual([(line['text'], line['summary'], line['author']) for line in lines], [('one', 'first', 't'), ('new', None, None)])
        self.assertEqual(len(lines[0]['hash']), 7)
        with self.assertRaises(git.GitError):
            git.blame(self.repo, 'new file.txt')

    def test_stage_all_takes_new_files_too(self):
        git.stage_all(self.repo)
        changes = {change['path']: change['code'] for change in git.changes(self.repo)}
        self.assertEqual(changes, {'dir/kept.txt': 'M ', 'gone.txt': 'D ', 'new file.txt': 'A '})

    def test_commit_only_one_path_leaves_the_rest_staged(self):
        git.stage(self.repo, 'new file.txt')
        git.stage(self.repo, 'dir/kept.txt')
        git.commit(self.repo, 'just the new file', only=['new file.txt'])
        changes = {change['path']: change['code'] for change in git.changes(self.repo)}
        self.assertEqual(changes, {'dir/kept.txt': 'M ', 'gone.txt': ' D'})

    def test_ignored_paths_in_one_call(self):
        (self.repo / '.gitignore').write_text('*.log\nbuild/\n')
        (self.repo / 'build').mkdir()
        (self.repo / 'app.log').write_text('x')
        self.assertEqual(git.ignored(self.repo, ['app.log', 'build', 'dir/kept.txt', 'new file.txt']), {'app.log', 'build'})
        self.assertEqual(git.ignored(self.repo, []), set())

    def test_stage_takes_the_path_literally(self):
        with self.assertRaises(git.GitError):
            git.stage(self.repo, '*.txt')
        self.assertEqual(git.changes(self.repo)[0]['code'][0], ' ')

    def test_worktree_place_main_and_linked(self):
        self.assertEqual(git.worktree_place(self.repo), {'kind': 'main'})
        linked = Path(self.tmp.name) / 'side'
        subprocess.run(['git', '-C', str(self.repo), 'worktree', 'add', '-q', '--detach', str(linked)], check=True, capture_output=True)
        place = git.worktree_place(linked)
        self.assertEqual(place['kind'], 'linked')
        self.assertEqual(Path(place['main']).resolve(), self.repo.resolve())
        self.assertEqual([path.resolve() for path in git.linked_worktrees(self.repo)], [linked.resolve()])


if __name__ == '__main__':
    unittest.main()
