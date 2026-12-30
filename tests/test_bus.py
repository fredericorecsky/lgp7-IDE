"""The bus (editor/bus.py): one pub/sub fanning terminal output/death and session commands out to every open
SSE stream (GET /api/stream, one thread per page on the ThreadingHTTPServer). A long poll per terminal would
exhaust the browser's six HTTP/1.1 connections per host and queue every other request behind a 25 s wait."""

import base64
import queue
import socket
import subprocess
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

from editor import api
from editor.api import Context
from editor.bus import Bus, MAX_QUEUED_EVENTS
from editor.db import Store
from editor.server import Handler
from editor.session import Session
from editor.settings import Settings
from editor.term import Terminals
from editor.worktrees import Worktrees


def next_event(q, timeout=10):
    return q.get(timeout=timeout)


class BusTest(unittest.TestCase):
    def test_subscribe_post_unsubscribe_and_drop_oldest(self):
        bus = Bus()
        id1, q1 = bus.subscribe()
        id2, q2 = bus.subscribe()
        bus.post({'kind': 'command', 'action': 'one'})
        self.assertEqual(next_event(q1)['action'], 'one')
        self.assertEqual(next_event(q2)['action'], 'one')
        bus.unsubscribe(id1)
        bus.post({'kind': 'command', 'action': 'two'})
        self.assertEqual(next_event(q2)['action'], 'two')
        with self.assertRaises(queue.Empty):
            q1.get(timeout=0.2)
        # a full queue drops the oldest, not the newest
        for i in range(MAX_QUEUED_EVENTS + 10):
            bus.post({'kind': 'term', 'id': 1, 'n': i})
        got = [next_event(q2, timeout=5)['n'] for _ in range(MAX_QUEUED_EVENTS)]
        self.assertEqual(got[0], 10)  # the oldest 10 were dropped
        self.assertEqual(got[-1], MAX_QUEUED_EVENTS + 9)
        bus.unsubscribe(id2)

    def test_terms_post_output_and_death_on_the_bus(self):
        bus = Bus()
        _, q = bus.subscribe()
        terms = Terminals(bus=bus)
        with tempfile.TemporaryDirectory() as folder:
            term_id = terms.spawn(Path(folder), command=['sh', '-c', 'echo bus-marker; exit 0'])
            try:
                events = []
                deadline = time.time() + 10
                while time.time() < deadline:
                    events.append(next_event(q))
                    term_events = [e for e in events if e['kind'] == 'term' and e['id'] == term_id]
                    seen = b''.join(base64.b64decode(e['chunk']) for e in term_events)
                    if b'bus-marker' in seen and any(not e['alive'] for e in term_events):
                        break
                term_events = [e for e in events if e['kind'] == 'term' and e['id'] == term_id]
                self.assertIn(b'bus-marker', b''.join(base64.b64decode(e['chunk']) for e in term_events))
                self.assertTrue(any(not e['alive'] for e in term_events))  # death is an event too
                # a killed terminal posts alive=false, waking the streams
                other = terms.spawn(Path(folder), command=['sh', '-c', 'sleep 30'])  # no output to drain
                terms.close(other)
                deadline = time.time() + 5
                death = None
                while time.time() < deadline:
                    ev = next_event(q)
                    if ev['kind'] == 'term' and ev['id'] == other and not ev['alive']:
                        death = ev
                        break
                self.assertIsNotNone(death)
            finally:
                terms.close_all()

    def test_session_posts_commands_on_the_bus(self):
        bus = Bus()
        _, q = bus.subscribe()
        session = Session(bus=bus)
        session.send_command({'action': 'notify', 'title': 't', 'text': 'hi'})
        ev = next_event(q)
        self.assertEqual((ev['kind'], ev['action']), ('command', 'notify'))
        # the old command channel still works alongside
        self.assertEqual(session.commands_after(0, wait_sec=0)['commands'][0]['action'], 'notify')

    def test_delete_note_kills_its_terminal_by_label_when_the_mapping_is_gone(self):
        # server.py wires on_notes_removed to close the mapped term ids AND, by label, the notes' terminals —
        # a note_terms row cleared at a restart must not leak the PTY.
        terms = Terminals()
        with tempfile.TemporaryDirectory() as folder:
            store = Store(Path(folder) / 'lgp7-ide.db')
            session = Session(store=store)

            def kill_note_terms(term_ids, note_ids=()):  # what server.py wires
                for t in term_ids:
                    if terms.alive(t):
                        terms.close(t)
                for n in note_ids:
                    terms.close_by_label(f'note {n}')

            session.on_notes_removed = kill_note_terms
            try:
                note_id = session.add_note({'worktree': 'w', 'path': '', 'on': 'worktree', 'from_line': None,
                                            'to_line': None, 'quote': None, 'text': '', 'title': 'rb',
                                            'steps': [{'text': 's', 'command': 'ls'}]})
                term_id = terms.spawn(Path(folder), fresh=True, label=f'note {note_id}')
                session.set_note_term(note_id, term_id)
                self.assertTrue(terms.alive(term_id))
                store.clear_note_terms()  # the restart case: mapping gone, PTY alive
                session.delete_note(note_id)
                self.assertFalse(terms.alive(term_id))  # found by label, killed
            finally:
                terms.close_all()
                store.close()

    def test_server_wiring_like_serve(self):
        # the same wiring as server.py: bus shared by session and terms, Context carries it, a removed note's
        # terminal dies and a 'notes' command goes out on the bus
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder).resolve()
            subprocess.run(['git', 'init', '-q', str(folder / 'repo')], check=True)
            store = Store(folder / 'lgp7-ide.db')
            bus = Bus()
            _, q = bus.subscribe()
            session = Session(store=store, bus=bus)
            terms = Terminals(bus=bus)
            session.on_notes_removed = lambda term_ids, note_ids=(): (
                [terms.close(t) for t in term_ids if terms.alive(t)],
                [terms.close_by_label(f'note {n}') for n in note_ids],
            )
            ctx = Context(settings=None, worktrees=Worktrees(folder, 1, frozenset()), session=session, terms=terms, bus=bus)
            try:
                note_id = session.add_note({'worktree': 'repo', 'path': '', 'on': 'worktree', 'from_line': None,
                                            'to_line': None, 'quote': None, 'text': '', 'title': 'rb',
                                            'steps': [{'text': 's', 'command': 'ls'}]})
                term = api.put_note_term(ctx, {}, {'worktree': 'repo', 'note_id': note_id})
                api.put_note_delete(ctx, {'id': str(note_id)})
                self.assertFalse(terms.alive(term['id']))
                commands = []
                deadline = time.time() + 5
                while time.time() < deadline:
                    ev = next_event(q)
                    if ev['kind'] == 'command' and ev.get('action') == 'notes':
                        commands.append(ev)
                        if any(note_id in e.get('removed', []) for e in commands):
                            break
                self.assertTrue(any(note_id in e.get('removed', []) for e in commands))
            finally:
                terms.close_all()
                store.close()

    def test_sse_stream_end_to_end(self):
        # a real server: GET /api/stream holds open and pushes `data:` frames as events are posted; closing the
        # socket unsubscribes. One thread per open stream on the ThreadingHTTPServer.
        bus = Bus()
        session = Session(bus=bus)
        with socket.socket() as s:  # a free port, so the Host check (settings.port) passes
            s.bind(('127.0.0.1', 0))
            port = s.getsockname()[1]
        settings = Settings(root=Path('/tmp'), max_depth=1, exclude=frozenset(), directories=(), port=port, max_text_bytes=100)
        Handler.context = Context(settings=settings, worktrees=None, session=session, bus=bus)
        server = ThreadingHTTPServer(('127.0.0.1', port), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            sock = socket.create_connection(('127.0.0.1', port), timeout=10)
            sock.sendall(f'GET /api/stream HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nX-Editor: 1\r\n\r\n'.encode())
            f = sock.makefile('rb')
            headers = {}
            while True:
                line = f.readline().decode().strip()
                if not line:
                    break
                if ':' in line:
                    k, v = line.split(':', 1)
                    headers[k.strip().lower()] = v.strip()
            self.assertEqual(headers['content-type'], 'text/event-stream; charset=utf-8')
            self.assertEqual(len(bus._subs), 1)
            session.send_command({'action': 'notify', 'title': 'hi'})
            frame = f.readline().decode().strip()  # data: {...}
            self.assertTrue(frame.startswith('data: '), frame)
            import json
            self.assertEqual(json.loads(frame[6:])['action'], 'notify')
            f.close()
            sock.shutdown(socket.SHUT_RDWR)  # the page went away (a real disconnect, not just a close)
            sock.close()
            # the writes after the disconnect hit the dead socket (the first may still buffer): the handler
            # then unsubscribes
            session.send_command({'action': 'notify', 'title': 'bye'})
            session.send_command({'action': 'notify', 'title': 'bye2'})
            deadline = time.time() + 5
            while time.time() < deadline and bus._subs:
                time.sleep(0.1)
            self.assertEqual(bus._subs, {})  # unsubscribed after the disconnect was noticed
            server.shutdown()
        finally:
            server.server_close()


if __name__ == '__main__':
    unittest.main()
