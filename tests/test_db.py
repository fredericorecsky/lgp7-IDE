import tempfile
import unittest
from pathlib import Path

from editor.db import Store
from editor.session import Session, MAX_NOTES


def a_note(text='hello', worktree='main', path='a.py'):
    return {'worktree': worktree, 'path': path, 'on': 'file', 'from_line': None, 'to_line': None, 'quote': None, 'text': text}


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
            # ids continue after the restart, no collision
            self.assertEqual(second.add_note(a_note('after')), ids[2] + 1)
            self.assertEqual(len(Store(path).load_notes(MAX_NOTES)), 3)
            again.close()

    def test_only_the_latest_max_notes_are_kept_on_insert_and_on_load(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'lgp7-ide.db'
            store = Store(path)
            session = Session(store=store)
            for i in range(MAX_NOTES + 10):
                session.add_note(a_note(f'n{i}'))
            self.assertEqual(len(session.notes()), MAX_NOTES)
            self.assertEqual(session.notes()[0]['text'], 'n10')
            store.close()
            reopened = Session(store=Store(path))
            self.assertEqual(len(reopened.notes()), MAX_NOTES)
            self.assertEqual(reopened.notes()[0]['text'], 'n10')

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


if __name__ == '__main__':
    unittest.main()
