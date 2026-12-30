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

    def test_probe_and_tail_replay(self):
        # the term view's open: probe where the buffer ends (after beyond the end, no wait -> empty chunk + at),
        # then replay only the tail — never the whole multi-MB buffer in one write
        terms = Terminals()
        with tempfile.TemporaryDirectory() as folder:
            term_id = terms.spawn(Path(folder), command=['sh', '-c', 'for i in $(seq 1 2000); do echo "line $i padding padding padding"; done; sleep 30'])
            try:
                deadline = time.time() + 10
                while time.time() < deadline:
                    probe = terms.output_after(term_id, 2**53 - 1, wait_sec=0)
                    if probe['at'] > 30000:
                        break
                    time.sleep(0.1)
                probe = terms.output_after(term_id, 2**53 - 1, wait_sec=0)
                self.assertEqual(probe['chunk'], '')  # after beyond the end: no wait, empty chunk, the cursor
                self.assertGreater(probe['at'], 30000)
                self.assertTrue(probe['alive'])
                tail = terms.output_after(term_id, max(0, probe['at'] - 128 * 1024), wait_sec=0)
                self.assertLessEqual(len(base64.b64decode(tail['chunk'])), 128 * 1024 + 64)
                self.assertEqual(tail['at'], probe['at'])
                # the wait parameter reaches the endpoint
                from editor.api import Context, get_term_output
                ctx = Context(settings=None, worktrees=None, terms=terms)
                t0 = time.time()
                out = get_term_output(ctx, {'id': str(term_id), 'after': str(2**53 - 1), 'wait': '0'})
                self.assertLess(time.time() - t0, 1)
                self.assertEqual(out['chunk'], '')
            finally:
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

    def test_fresh_spawns_are_their_own_and_file_terms_persist_until_killed(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            terms = Terminals()
            try:
                a = terms.spawn(folder, fresh=True, label='note 1')
                b = terms.spawn(folder, fresh=True)
                shared = terms.spawn(folder)
                self.assertNotEqual(a, b)
                self.assertNotEqual(a, shared)  # a fresh one is never the worktree's shared terminal
                self.assertTrue(terms.alive(a))
                self.assertFalse(terms.alive(9999))
                # a runbook file's terminal: same (folder, path) -> the same live one
                t1 = terms.attach_file_term(folder, 'ops.md', label='repo/ops.md')
                self.assertEqual(terms.attach_file_term(folder, 'ops.md', label='repo/ops.md'), t1)
                self.assertNotEqual(terms.attach_file_term(folder, 'other.md', label='repo/other.md'), t1)
                terms.close(t1)
                self.assertFalse(terms.alive(t1))
                t3 = terms.attach_file_term(folder, 'ops.md', label='repo/ops.md')  # killed: re-spawned
                self.assertNotEqual(t3, t1)
                self.assertIn('note 1', {t.get('label') for t in terms.list()})
                self.assertIn('repo/ops.md', {t.get('label') for t in terms.list()})
            finally:
                terms.close_all()

    def test_note_term_and_file_term_endpoints(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder).resolve()
            (folder / 'repo').mkdir()
            import subprocess
            subprocess.run(['git', 'init', '-q', str(folder / 'repo')], check=True)
            (folder / 'repo' / 'ops.md').write_text('---\ntype: ops.runbook\n---\n')
            from editor.db import Store
            from editor.session import Session
            terms = Terminals()
            store = Store(folder / 'lgp7-ide.db')
            session = Session(store=store)
            killed = []

            def kill_note_terms(ids, note_ids=()):  # what server.py wires: end the removed notes' terminals
                killed.extend(ids)
                for t in ids:
                    if terms.alive(t):
                        terms.close(t)
                for n in note_ids:  # by label too, when the mapping is gone
                    terms.close_by_label(f'note {n}')

            session.on_notes_removed = kill_note_terms
            ctx = Context(settings=None, worktrees=Worktrees(folder, 1, frozenset()), session=session, terms=terms)
            try:
                note_id = session.add_note({'worktree': 'repo', 'path': '', 'on': 'worktree', 'from_line': None,
                                              'to_line': None, 'quote': None, 'text': '', 'title': 'rb',
                                              'steps': [{'text': 's', 'command': 'ls'}]})
                first = api.put_note_term(ctx, {}, {'worktree': 'repo', 'note_id': note_id})
                second = api.put_note_term(ctx, {}, {'worktree': 'repo', 'note_id': note_id})
                self.assertTrue(first['fresh'])
                self.assertEqual(first['id'], second['id'])  # mapped and alive: the same terminal
                self.assertFalse(second['fresh'])
                self.assertEqual(session.note_term(note_id), first['id'])
                with self.assertRaises(FileNotFoundError):
                    api.put_note_term(ctx, {}, {'worktree': 'repo', 'note_id': 999})
                # deleting the note (the UI's path) ends its terminal
                session.delete_note(note_id)
                self.assertEqual(killed, [first['id']])
                self.assertFalse(terms.alive(first['id']))
                # a runbook file tab's terminal: same path -> the same one, across re-opens
                f1 = api.put_file_term(ctx, {}, {'worktree': 'repo', 'path': 'ops.md'})
                self.assertEqual(api.put_file_term(ctx, {}, {'worktree': 'repo', 'path': 'ops.md'})['id'], f1['id'])
            finally:
                terms.close_all()
                store.close()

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


class MarkCaptureTest(unittest.TestCase):
    """The OSC 133/7771 marks the injected shell hooks emit: split across reads, stripped from the client's
    stream, valid only with the terminal's nonce; a linked pasted step captures the next command's output."""

    def test_feed_marks_splits_strips_and_validates_the_nonce(self):
        from editor.term import Terminal, _feed_marks, _parse_mark
        term = Terminal(1, 0, 0, Path('/'), 80, 24, nonce='abc')
        clean, events = _feed_marks(term, b'pre\x1b]133;C;ab')  # split mid-mark: carried, not emitted
        self.assertEqual((clean, events), (b'pre', []))
        self.assertEqual(term._carry, b'\x1b]133;C;ab')
        clean, events = _feed_marks(term, b'c\x1b\\mid\x1b]133;D;0;abc\x07post')
        self.assertEqual(clean, b'midpost')  # the marks are stripped from the client's stream
        self.assertEqual([(e['kind'], e['payload']) for e in events], [('133', b'C;abc'), ('133', b'D;0;abc')])
        self.assertEqual(term._carry, b'')
        # a forged nonce: still stripped from the stream, but no valid event (the parser rejects it)
        clean, events = _feed_marks(term, b'x\x1b]133;D;0;forged\x07y')
        self.assertEqual(clean, b'xy')
        self.assertEqual(len(events), 1)
        self.assertIsNone(_parse_mark(term, '133', events[0]['payload']))
        self.assertEqual(_parse_mark(term, '133', b'D;0;abc'), {'mark': 'D', 'arg': '0'})
        self.assertEqual(_parse_mark(term, '7771', b'lgp7;E;echo a; b;abc')['command'], 'echo a; b')  # ; in the command
        self.assertIsNone(_parse_mark(term, '133', b'D;0;other'))
        self.assertIsNone(_parse_mark(term, '7771', b'other;E;x;abc'))

    def test_shell_argv_env_integrates_zsh_and_bash_only(self):
        from editor.term import SHELL_HOOKS, _shell_argv_env
        argv, env = _shell_argv_env('/bin/zsh')
        self.assertEqual((argv, env), (['/bin/zsh'], {'ZDOTDIR': str(SHELL_HOOKS / 'zsh')}))
        self.assertTrue((SHELL_HOOKS / 'zsh' / '.zshrc').is_file())
        argv, env = _shell_argv_env('/usr/bin/bash')
        self.assertEqual(argv[:2], ['/usr/bin/bash', '--rcfile'])
        self.assertTrue(Path(argv[2]).is_file())
        self.assertEqual(_shell_argv_env('/bin/fish'), (['/bin/fish'], {}))  # no hooks: paste works, capture doesn't

    def test_bash_hooks_capture_the_linked_steps_output_and_strip_marks(self):
        from editor.term import SHELL_HOOKS
        terms = Terminals()
        done = []
        terms.on_command = lambda *args: done.append(args)
        with tempfile.TemporaryDirectory() as folder:
            rc = SHELL_HOOKS / 'bash' / 'rc'
            term_id = terms.spawn(Path(folder), command=['bash', '--rcfile', str(rc)])
            try:
                terms.link_step(term_id, 'echo hi-123; false', note=7, step=2)
                terms.write(term_id, b'echo hi-123; false\n')
                deadline = time.time() + 10
                while time.time() < deadline and not done:
                    terms.output_after(term_id, 0, wait_sec=0.5)
                self.assertTrue(done, 'the command finished but no D mark was captured')
                got_id, exit_code, text, command, seconds, pending = done[0]
                self.assertEqual((got_id, exit_code), (term_id, 1))  # false → exit 1
                self.assertEqual(text.strip(), 'hi-123')  # the echoed command line is not part of the output
                self.assertEqual(command, 'echo hi-123; false')  # "ran as" — the whole line
                self.assertEqual((pending['note'], pending['step']), (7, 2))
                self.assertGreaterEqual(seconds, 0)
                seen = collected(terms, term_id, b'hi-123')
                self.assertNotIn(b'\x1b]133', seen)  # the marks never reached the client's stream
                self.assertNotIn(b'\x1b]7771', seen)
                # the link is consumed: a later command without a paste captures nothing
                terms.write(term_id, b'echo again-456\n')
                deadline = time.time() + 10
                while time.time() < deadline and len(done) < 2:
                    terms.output_after(term_id, 0, wait_sec=0.5)
                self.assertEqual(len(done), 2)
                self.assertIsNone(done[1][5])  # no pending step this time
            finally:
                terms.close_all()

    def test_paste_is_bracketed_and_runs_only_on_enter(self):
        from editor.term import SHELL_HOOKS
        terms = Terminals()
        with tempfile.TemporaryDirectory() as folder:
            term_id = terms.spawn(Path(folder), command=['bash', '--rcfile', str(SHELL_HOOKS / 'bash' / 'rc')])
            try:
                # paste "echo pasted-789" — it lands as one bracketed block, unexecuted
                terms.paste(term_id, 'echo pasted-789')
                seen = collected(terms, term_id, b'[200~')  # the PTY echoes the paste sequence (ESC as ^[)
                self.assertIn(b'^[[200~echo pasted-789^[[201~', seen)  # the PTY echoes ESC as ^[
                self.assertNotIn(b'pasted-789\r\n', seen.replace(b'[200~echo pasted-789[201~', b''))  # not run yet
                terms.write(term_id, b'\n')  # the user presses Enter
                seen = collected(terms, term_id, b'pasted-789\r\n')
                self.assertIn(b'pasted-789\r\n', seen)
            finally:
                terms.close_all()

    def test_api_paste_links_the_step_and_the_result_lands_on_the_note(self):
        from editor.bus import Bus
        from editor.db import Store
        from editor.session import Session
        from editor.settings import Settings
        from editor.term import SHELL_HOOKS
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            repo = root / 'repo'
            repo.mkdir()
            import subprocess
            subprocess.run(['git', 'init', '-q', '-b', 'main', str(repo)], check=True)
            store = Store(root / 't.db')
            session = Session(store)
            note_id = session.add_note({'worktree': 'repo', 'path': '', 'on': 'file', 'from_line': None, 'to_line': None,
                                         'quote': None, 'text': '', 'title': 'rb',
                                         'steps': [{'text': 'run it', 'command': 'echo captured-xyz'}]})
            bus = Bus()
            _, q = bus.subscribe()
            terms = Terminals(bus=bus)
            ctx = Context(settings=Settings(root=root, max_depth=1, exclude=frozenset(), directories=(), port=8765,
                                            max_text_bytes=10000),
                          worktrees=Worktrees(root, 1, frozenset()), session=session, mcp_token='t', terms=terms, bus=bus)
            terms.on_command = lambda *args: api.term_command_done(ctx, *args)
            try:
                term_id = terms.spawn(repo, command=['bash', '--rcfile', str(SHELL_HOOKS / 'bash' / 'rc')])
                answer = api.put_term_paste(ctx, {}, {'id': term_id, 'text': 'echo captured-xyz', 'note': note_id, 'step': 1,
                                                      'values': {'region': 'eu-1'}})
                self.assertTrue(answer['ok'])
                terms.write(term_id, b'\n')  # Enter runs the pasted line
                deadline = time.time() + 10
                step = None
                while time.time() < deadline:
                    terms.output_after(term_id, 0, wait_sec=0.5)
                    step = session.full_note(note_id)['steps'][0]
                    if step.get('result'):
                        break
                self.assertIn('captured-xyz', step['result'])
                self.assertTrue(step['result'].startswith('vars: region=eu-1\n'))  # which values the step ran with
                self.assertTrue(step['done'])  # exit 0 ticks the step
                event = None
                deadline = time.time() + 5
                while time.time() < deadline:  # set_step also posts a notes command; wait for the step_output one
                    event = q.get(timeout=5)
                    if event.get('action') == 'step_output':
                        break
                self.assertEqual((event['kind'], event['action'], event['note'], event['step'], event['exit']),
                                 ('command', 'step_output', note_id, 1, 0))
                self.assertIn('captured-xyz', event['output'])
                # a paste without a step just pastes
                api.put_term_paste(ctx, {}, {'id': term_id, 'text': 'echo plain'})
                with self.assertRaises(ValueError):
                    api.put_term_paste(ctx, {}, {'id': term_id, 'text': ''})
            finally:
                terms.close_all()
                store.close()


if __name__ == '__main__':
    unittest.main()
