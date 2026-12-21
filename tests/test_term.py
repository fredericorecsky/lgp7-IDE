import base64
import tempfile
import time
import unittest
from pathlib import Path

from editor import api
from editor.api import Context
from editor.term import Terminals
from editor.worktrees import Worktrees


def collected(terms: Terminals, term_id: int, want: bytes, timeout: float = 10.0) -> bytes:
    """Poll output_after until `want` shows up (or timeout); the bytes seen."""
    after = 0
    seen = b''
    deadline = time.time() + timeout
    while time.time() < deadline:
        out = terms.output_after(term_id, after, wait_sec=0.5)
        after = out['at']
        seen += base64.b64decode(out['chunk'])
        if want in seen:
            return seen
        if not out['alive'] and not out['chunk']:
            break
    return seen


class TerminalsTest(unittest.TestCase):
    def test_spawn_echo_resize_close(self):
        terms = Terminals()
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            term_id = terms.spawn(folder)
            try:
                terms.write(term_id, b'echo lgp7-term-marker\n')
                seen = collected(terms, term_id, b'lgp7-term-marker')
                self.assertIn(b'lgp7-term-marker', seen)
                self.assertIn(b'echo lgp7-term-marker', seen)  # the PTY echoes the input too
                terms.resize(term_id, 132, 43)  # must not raise; TIOCSWINSZ on the PTY
                out = terms.output_after(term_id, 0, wait_sec=0)
                self.assertTrue(out['alive'])
                self.assertGreater(out['at'], 0)
            finally:
                terms.close(term_id)
            # a closed terminal is gone: pollers wake with a KeyError (the API answers an error) and writes fail
            with self.assertRaises(KeyError):
                terms.output_after(term_id, out['at'], wait_sec=0)
            with self.assertRaises(KeyError):
                terms.write(term_id, b'x')
            terms.close_all()

    def test_a_command_that_exits_marks_the_terminal_dead(self):
        terms = Terminals()
        with tempfile.TemporaryDirectory() as folder:
            term_id = terms.spawn(Path(folder), command=['sh', '-c', 'echo bye; exit 3'])
            seen = collected(terms, term_id, b'bye')
            self.assertIn(b'bye', seen)
            deadline = time.time() + 5
            alive = True
            while time.time() < deadline:
                out = terms.output_after(term_id, 0, wait_sec=0.5)
                alive = out['alive']
                if not alive:
                    break
            self.assertFalse(alive)
            terms.close_all()

    def test_the_api_endpoints(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder).resolve()
            (folder / 'repo').mkdir()
            import subprocess
            subprocess.run(['git', 'init', '-q', str(folder / 'repo')], check=True)
            terms = Terminals()
            ctx = Context(settings=None, worktrees=Worktrees(folder, 1, frozenset()), terms=terms)
            try:
                term_id = api.put_term(ctx, {}, {'worktree': 'repo'})['id']
                api.put_term_input(ctx, {}, {'id': term_id, 'data': base64.b64encode(b'echo api-marker\n').decode()})
                out = api.get_term_output(ctx, {'id': str(term_id), 'after': '0'})
                seen = base64.b64decode(out['chunk'])
                deadline = time.time() + 10
                while b'api-marker' not in seen and time.time() < deadline:
                    out = api.get_term_output(ctx, {'id': str(term_id), 'after': str(out['at'])})
                    seen += base64.b64decode(out['chunk'])
                self.assertIn(b'api-marker', seen)
                api.put_term_resize(ctx, {}, {'id': term_id, 'cols': 100, 'rows': 30})
                api.put_term_kill(ctx, {}, {'id': term_id})
                with self.assertRaises(KeyError):
                    api.get_term_output(ctx, {'id': str(term_id), 'after': '0'})
            finally:
                terms.close_all()

    def test_list_info_and_resize_tracking(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder).resolve()
            other = folder / 'other'
            other.mkdir()
            terms = Terminals()
            try:
                first = terms.spawn(folder)
                second = terms.spawn(other, command=['sh', '-c', 'exit 0'])  # another folder: its own terminal
                listing = terms.list()
                self.assertEqual([term['id'] for term in listing], [first, second])
                self.assertEqual(listing[0]['cwd'], str(folder))
                self.assertEqual((listing[0]['cols'], listing[0]['rows']), (80, 24))
                terms.resize(first, 132, 43)
                self.assertEqual((terms.list()[0]['cols'], terms.list()[0]['rows']), (132, 43))
                info = terms.info(first)
                self.assertEqual(info['pid'], terms.list()[0]['pid'])
                self.assertTrue(info['alive'])
                self.assertEqual(info['env']['TERM'], 'xterm-256color')
                self.assertEqual(info['env']['COLORTERM'], 'truecolor')
                self.assertIn('SHELL', info['env'])
                self.assertTrue(info['os'])
                deadline = time.time() + 5
                while terms.list()[1]['alive'] and time.time() < deadline:
                    time.sleep(0.1)
                self.assertFalse(terms.list()[1]['alive'])  # the exited shell is marked dead
                terms.close(first)
                self.assertEqual([term['id'] for term in terms.list()], [second])
                with self.assertRaises(KeyError):
                    terms.info(first)
            finally:
                terms.close_all()

    def test_one_terminal_per_folder_spawn_returns_the_running_one(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            other = folder / 'other'
            other.mkdir()
            terms = Terminals()
            try:
                first = terms.spawn(folder)
                self.assertEqual(terms.spawn(folder), first)  # already running there: the same one
                self.assertEqual(len(terms.list()), 1)
                second = terms.spawn(other)
                self.assertNotEqual(second, first)  # another folder gets its own
                terms.close(first)
                third = terms.spawn(folder)  # the old one is gone: a new shell
                self.assertNotEqual(third, first)
                self.assertEqual(len(terms.list()), 2)
            finally:
                terms.close_all()

    def test_the_api_list_and_info_endpoints(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder).resolve()
            (folder / 'repo').mkdir()
            import subprocess
            subprocess.run(['git', 'init', '-q', str(folder / 'repo')], check=True)
            terms = Terminals()
            ctx = Context(settings=None, worktrees=Worktrees(folder, 1, frozenset()), terms=terms)
            try:
                term_id = api.put_term(ctx, {}, {'worktree': 'repo'})['id']
                listed = api.get_terms(ctx, {})['terms']
                self.assertEqual([term['id'] for term in listed], [term_id])
                self.assertEqual(listed[0]['cwd'], str(folder / 'repo'))
                info = api.get_term_info(ctx, {'id': str(term_id)})
                self.assertEqual(info['id'], term_id)
                self.assertIn('env', info)
                self.assertIn('os', info)
                api.put_term_kill(ctx, {}, {'id': term_id})
                self.assertEqual(api.get_terms(ctx, {})['terms'], [])
                with self.assertRaises(KeyError):
                    api.get_term_info(ctx, {'id': str(term_id)})
            finally:
                terms.close_all()


if __name__ == '__main__':
    unittest.main()
