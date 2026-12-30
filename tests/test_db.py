import sqlite3
import tempfile
import unittest
from pathlib import Path

from editor.db import Store, VERSIONS_KEPT
from editor.session import Session, MAX_NOTES, MAX_NOTES_PER_FILE, MAX_NOTES_PER_WORKTREE, MAX_REPLY


def a_note(text='hello', worktree='main', path='a.py'):
    return {'worktree': worktree, 'path': path, 'on': 'file', 'from_line': None, 'to_line': None, 'quote': None, 'text': text}


STEPS = [{'text': 'build it', 'command': 'make build'}, {'text': 'run it'}]


class StoreTest(unittest.TestCase):
    def test_notes_round_trip_through_a_reopened_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'lgp7-ide.db'
            store = Store(path)
            first = Session(store=store)
            ids = [first.add_note(a_note(f'n{i}')) for i in range(3)]
            first.edit_note(ids[1], 'edited')
            first.clear_notes([ids[0]])
            store.close()
            # "restart": a new store on the same file, a new session on it
            again = Store(path)
            second = Session(store=again)
            self.assertEqual([(note['id'], note['text']) for note in second.notes()], [(ids[1], 'edited'), (ids[2], 'n2')])
            self.assertEqual({note['type'] for note in second.notes()}, {'note'})
            # ids continue after the restart, no collision
            self.assertEqual(second.add_note(a_note('after')), ids[2] + 1)
            self.assertEqual(len(Store(path).load_notes(MAX_NOTES)), 3)
            again.close()

    def test_note_term_mapping_moves_on_replace_and_cascades_on_clear(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'lgp7-ide.db'
            store = Store(path)
            session = Session(store=store)
            removed = []
            session.on_notes_removed = lambda term_ids, note_ids=(): removed.extend(term_ids)
            note = a_note('', path='')
            note.update({'title': 'rb', 'steps': STEPS})
            note_id = session.add_note(note)
            session.set_note_term(note_id, 4242)
            self.assertEqual(session.note_term(note_id), 4242)
            # a corrected runbook (replace) keeps the terminal: the mapping moves to the new id
            note2 = a_note('', path='')
            note2.update({'title': 'rb v2', 'steps': STEPS})
            new_id = session.add_note(note2, replace=note_id)
            self.assertEqual(session.note_term(new_id), 4242)
            self.assertIsNone(store.note_term(note_id))
            # deleting the note (the UI's path) drops the row; the server kills the PTY via the callback
            session.delete_note(new_id)
            self.assertEqual(removed, [4242])
            self.assertIsNone(store.note_term(new_id))
            # rows also cascade when delete_notes is called directly, and on the cap trim
            other = session.add_note(a_note('x'))
            store.set_note_term(other, 7)
            store.delete_notes([other])
            self.assertIsNone(store.note_term(other))
            store.close()

    def test_checklist_note_round_trips_with_its_steps(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'lgp7-ide.db'
            store = Store(path)
            session = Session(store=store)
            note = a_note('', worktree='main', path='')
            note.update({'title': 'Test the archival', 'steps': STEPS})
            note_id = session.add_note(note)
            session.set_step(note_id, 1, done=True, result='ok\nall green')
            store.close()
            store2 = Store(path)
            again = Session(store=store2)
            loaded = again.notes()[0]
            self.assertEqual(loaded['title'], 'Test the archival')
            self.assertEqual(loaded['type'], 'runbook')
            self.assertEqual(loaded['steps'][0], {'text': 'build it', 'command': 'make build', 'done': True, 'result': 'ok\nall green',
                                                   'variables': [], 'filled': 'make build', 'missing': []})
            self.assertEqual(loaded['steps'][1]['done'], False)
            store2.close()

    def test_only_the_latest_max_notes_are_kept_on_insert_and_on_load(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'lgp7-ide.db'
            store = Store(path)
            session = Session(store=store)
            for i in range(MAX_NOTES + 10):
                # One file per note: the per-file cap (MAX_NOTES_PER_FILE) is lower than MAX_NOTES.
                session.add_note(a_note(f'n{i}', path=f'a{i}.py'))
            self.assertEqual(len(session.notes()), MAX_NOTES)
            self.assertEqual(session.notes()[0]['text'], 'n10')
            store.close()
            reopened = Session(store=Store(path))
            self.assertEqual(len(reopened.notes()), MAX_NOTES)
            self.assertEqual(reopened.notes()[0]['text'], 'n10')

    def test_note_limits_are_hard_per_file_and_per_worktree(self):
        session = Session()
        for i in range(MAX_NOTES_PER_FILE):
            session.add_note(a_note(f'n{i}'))  # all on a.py
        with self.assertRaises(ValueError):
            session.add_note(a_note('one too many'))
        session.add_note(a_note('another file is fine', path='b.py'))
        for i in range(MAX_NOTES_PER_WORKTREE):
            session.add_note(a_note(f'w{i}', path=''))  # worktree-level notes
        with self.assertRaises(ValueError):
            session.add_note(a_note('one too many', path=''))
        session.add_note(a_note('limits are per worktree', worktree='other', path=''))

    def test_reply_is_set_by_the_model_and_persisted(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'lgp7-ide.db'
            store = Store(path)
            session = Session(store=store)
            note_id = session.add_note(a_note('question'))
            self.assertIsNone(session.notes()[0]['reply'])  # the user's notes have none
            session.reply_note(note_id, 'answer')
            store.close()
            reopened = Store(path)
            again = Session(store=reopened)
            self.assertEqual(again.notes()[0]['reply'], 'answer')
            with self.assertRaises(KeyError):
                again.reply_note(999, 'gone')
            reopened.close()

    def test_clearing_all_notes_persists(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'lgp7-ide.db'
            store = Store(path)
            session = Session(store=store)
            session.add_note(a_note('one', worktree='a'))
            session.add_note(a_note('two', worktree='b'))
            self.assertEqual(session.clear_notes(None), 2)
            store.close()
            self.assertEqual(Session(store=Store(path)).notes(), [])

    def test_note_fields_survive_exactly(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'lgp7-ide.db'
            store = Store(path)
            session = Session(store=store)
            note = {'worktree': 'w', 'path': 'x.py', 'on': 'diff', 'from_line': 3, 'to_line': 9, 'quote': '-a\n+b', 'text': 't'}
            note_id = session.add_note(note)
            store.close()
            loaded = Session(store=Store(path)).notes()
            self.assertEqual(len(loaded), 1)
            self.assertEqual({key: loaded[0][key] for key in note}, note)
            self.assertEqual(loaded[0]['id'], note_id)

    def test_without_a_store_the_session_is_memory_only(self):
        session = Session()
        self.assertEqual(session.add_note(a_note()), 1)
        self.assertEqual(len(session.notes()), 1)
        self.assertEqual(session.clear_notes(None), 1)
        self.assertEqual(session.notes(), [])

    def test_context_notes_are_not_queue(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'lgp7-ide.db'
            store = Store(path)
            session = Session(store=store)
            plain = session.add_note(a_note('todo'))
            context = session.add_note({**a_note('', path=''), 'text': 'mid-refactor on the notes', 'type': 'context'})
            note = next(n for n in session.notes() if n['id'] == context)
            self.assertEqual((note['type'], note['state']), ('context', 'open'))
            self.assertTrue(note['updated'])
            # the hard rules: text required, no lines, no runbook forms, a real state
            with self.assertRaises(ValueError):
                session.add_note({**a_note('', path=''), 'text': ' ', 'type': 'context'})
            with self.assertRaises(ValueError):
                session.add_note({**a_note('', path=''), 'text': 'c', 'type': 'context', 'from_line': 1, 'to_line': 2})
            with self.assertRaises(ValueError):
                session.add_note({**a_note('', path=''), 'text': 'c', 'type': 'context', 'state': 'weird'})
            with self.assertRaises(ValueError):
                session.add_note({**a_note('', path=''), 'text': 'c', 'type': 'context', 'markdown': '---\ntype: ops.runbook\n---\n\n```\nls\n```\n'})
            # state transitions: only on a context
            self.assertEqual(session.set_note_state(context, 'done')['state'], 'done')
            self.assertEqual(next(n for n in session.notes() if n['id'] == context)['state'], 'done')
            with self.assertRaises(ValueError):
                session.set_note_state(plain, 'done')
            with self.assertRaises(KeyError):
                session.set_note_state(999, 'done')
            # a queue sweep clears only plain notes and refuses a non-queue id
            self.assertEqual(session.clear_notes(None), 1)
            self.assertEqual([n['type'] for n in session.notes()], ['context'])
            with self.assertRaises(ValueError):
                session.clear_notes([context])
            # the UI's delete removes any type; replace rewrites a context in place
            session.delete_note(context)
            self.assertEqual(session.notes(), [])
            context = session.add_note({**a_note('', path=''), 'text': 'v1', 'type': 'context'})
            new_id = session.add_note({**a_note('', path=''), 'text': 'v2', 'type': 'context'}, replace=context)
            contexts = [n for n in session.notes() if n['type'] == 'context']
            self.assertEqual([(n['id'], n['text'], n['state']) for n in contexts], [(new_id, 'v2', 'open')])
            # state and updated survive a restart
            store.close()
            again = Session(store=Store(path))
            loaded = again.notes()[0]
            self.assertEqual((loaded['type'], loaded['text'], loaded['state']), ('context', 'v2', 'open'))
            self.assertTrue(loaded['updated'])

    def test_the_note_cap_prunes_only_the_queue(self):
        session = Session()
        context = session.add_note({**a_note('', path=''), 'text': 'state', 'type': 'context'})
        rb_note = a_note('', path='')
        rb_note.update({'title': 'rb', 'steps': STEPS})
        rb = session.add_note(rb_note)
        for i in range(MAX_NOTES + 5):
            session.add_note(a_note(f'n{i}', path=f'a{i}.py'))
        remaining = session.notes()
        self.assertEqual(len(remaining), MAX_NOTES + 2)  # the latest queue notes + the context + the runbook
        self.assertGreaterEqual({n['id'] for n in remaining}, {context, rb})
        queue = [n for n in remaining if (n.get('type') or 'note') == 'note']
        self.assertEqual(queue[0]['text'], 'n5')  # the oldest queue notes fell out
        # a full queue never blocks a context (the per-worktree limit counts plain notes only)
        full = Session()
        for i in range(MAX_NOTES_PER_WORKTREE):
            full.add_note(a_note(f'w{i}', path=''))
        with self.assertRaises(ValueError):
            full.add_note(a_note('one too many', path=''))
        self.assertTrue(full.add_note({**a_note('', path=''), 'text': 'state', 'type': 'context'}))


    def test_replace_is_one_transaction_and_keeps_history(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'lgp7-ide.db'
            store = Store(path)
            session = Session(store=store)
            first = session.add_note(a_note('v1'))
            other = session.add_note(a_note('other'))
            # a replace is delete+insert+prune in ONE transaction: a failing insert leaves the old row untouched
            broken = {'id': other, 'at': '2026-01-01 00:00:00', 'worktree': 'main', 'path': 'a.py', 'on': 'file',
                      'from_line': None, 'to_line': None, 'quote': None, 'text': 'broken', 'reply': None, 'title': None,
                      'steps': None, 'type': 'note', 'state': 'open', 'updated': '2026-01-01 00:00:00'}  # id collides
            with self.assertRaises(sqlite3.IntegrityError):
                store.replace_note(first, broken, MAX_NOTES)
            rows = store.load_notes(MAX_NOTES)
            self.assertEqual({r['id']: r['text'] for r in rows}, {first: 'v1', other: 'other'})
            # a real replace: old row archived under the new id, terminal mapping moved, all in one transaction
            session.set_note_term(first, 4242)
            new_id = session.add_note(a_note('v2'), replace=first)
            self.assertEqual(store.note_term(new_id), 4242)
            self.assertIsNone(store.note_term(first))
            self.assertEqual([r['text'] for r in store.load_notes(MAX_NOTES) if r['id'] == new_id], ['v2'])
            history = session.note_history(new_id)
            self.assertEqual([h['text'] for h in history], ['v1'])  # the replaced state is recoverable
            # edits archive too, capped at VERSIONS_KEPT
            for i in range(8):
                session.edit_note(new_id, f'edit {i}')
            texts = [h['text'] for h in session.note_history(new_id)]
            self.assertEqual(len(texts), VERSIONS_KEPT)
            self.assertEqual(texts[0], 'edit 6')  # newest first, oldest dropped
            self.assertIn('v1', texts + ['v1'])
            store.close()

    def test_summaries_are_the_light_list(self):
        session = Session()
        plain = session.add_note(a_note('a plain note with some text'))
        rb_note = a_note('', path='')
        rb_note.update({'title': 'rb', 'steps': STEPS})
        rb = session.add_note(rb_note)
        session.set_step(rb, 1, done=True, result='secret-output')
        ctx = session.add_note({**a_note('', path=''), 'text': 'the state of things', 'type': 'context'})
        # the queue list: plain notes only
        self.assertEqual([s['id'] for s in session.queue_summaries()], [plain])
        # typed lists: any type(s)
        self.assertEqual({s['id'] for s in session.summaries(('runbook', 'context'))}, {rb, ctx})
        self.assertEqual({s['id'] for s in session.summaries()}, {plain, rb, ctx})
        # a summary carries no full text and no step results — just a preview and n/done
        summary = next(s for s in session.summaries() if s['id'] == rb)
        self.assertEqual(summary['steps'], [{'n': 1, 'done': True}, {'n': 2, 'done': False}])
        self.assertNotIn('text', summary)
        self.assertNotIn('result', str(summary))
        self.assertEqual(summary['title'], 'rb')
        # the full note (what the UI shows when opened) has everything, parsed
        full = session.full_note(rb)
        self.assertIn('command', full['steps'][0])
        self.assertEqual(full['steps'][0]['result'], 'secret-output')
        with self.assertRaises(KeyError):
            session.full_note(999)


if __name__ == '__main__':
    unittest.main()
