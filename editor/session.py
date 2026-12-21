"""What clients share through the server.

- The view: the UI publishes its worktree, open tabs, active tab, selection and the text of tabs with unsaved
  changes, replacing what it published before. Other clients (the MCP client) read it. In memory only: gone when the
  editor stops.
- Notes: the user leaves a note on lines of a file, a file or the worktree for another client to read, and may edit
  or delete it; that client clears it. Every change tells the UI (a 'notes' command). Kept in the installation's
  database (editor/db.py), so a restart keeps them; without a store they stay in memory only.
- Commands: another client asks the UI to open or close a tab; the UI waits for them (long poll). In memory only.
"""

import itertools
import threading
import time

COMMAND_WAIT_SEC = 25
MAX_COMMANDS = 100
MAX_NOTES = 200


class Session:
    def __init__(self, store=None):
        """store: an editor.db.Store, when the notes should survive a restart (loaded here, written on every
        change, all under this lock). Without one the notes are memory only."""
        self._lock = threading.Condition()
        self._view: dict | None = None
        self._view_at: float | None = None
        self._store = store
        self._notes: list[dict] = store.load_notes(MAX_NOTES) if store else []
        self._note_ids = itertools.count(store.max_id() + 1 if store else 1)
        self._commands: list[dict] = []
        self._command_seq = 0

    # The view

    def publish_view(self, view: dict) -> None:
        with self._lock:
            self._view = view
            self._view_at = time.time()

    def view(self) -> dict | None:
        """The last view a UI published, with its age in seconds, or None when no UI has published one."""
        with self._lock:
            if self._view is None:
                return None
            return {**self._view, 'age_sec': round(time.time() - self._view_at, 1)}

    # Notes

    def add_note(self, note: dict) -> int:
        with self._lock:
            note_id = next(self._note_ids)
            full = {'id': note_id, 'at': time.strftime('%Y-%m-%d %H:%M:%S'), **note}
            if self._store:
                self._store.insert_note(full, MAX_NOTES)
            self._notes.append(full)
            del self._notes[:-MAX_NOTES]
            self.send_command({'action': 'notes'})
            return note_id

    def edit_note(self, note_id: int, text: str) -> None:
        """A note's new text; KeyError when there is no such note (cleared meanwhile)."""
        with self._lock:
            note = next((note for note in self._notes if note['id'] == note_id), None)
            if note is None:
                raise KeyError(f'no note {note_id}')
            note['text'] = text
            if self._store:
                self._store.update_note(note_id, text)
            self.send_command({'action': 'notes'})

    def notes(self) -> list[dict]:
        with self._lock:
            return list(self._notes)

    def clear_notes(self, ids: list[int] | None) -> int:
        """Remove the notes with these ids (all of them when None); how many were removed."""
        with self._lock:
            before = len(self._notes)
            self._notes = [] if ids is None else [note for note in self._notes if note['id'] not in set(ids)]
            removed = before - len(self._notes)
            if removed:
                if self._store:
                    self._store.delete_notes(ids)
                self.send_command({'action': 'notes'})
            return removed

    # Commands for the UI

    def send_command(self, command: dict) -> int:
        with self._lock:
            self._command_seq += 1
            self._commands.append({'seq': self._command_seq, **command})
            del self._commands[:-MAX_COMMANDS]
            self._lock.notify_all()
            return self._command_seq

    def commands_after(self, seq: int, wait_sec: float = COMMAND_WAIT_SEC) -> dict:
        """Commands newer than `seq`, waiting up to `wait_sec` for one. seq < 0 answers at once with none, so a UI
        that just started skips what was sent before it."""
        with self._lock:
            if seq > self._command_seq:  # the editor restarted since the UI last asked: start over
                seq = -1
            if seq >= 0:
                self._lock.wait_for(lambda: self._command_seq > seq, timeout=wait_sec)
                newer = [command for command in self._commands if command['seq'] > seq]
            else:
                newer = []
            return {'commands': newer, 'last': self._command_seq}
