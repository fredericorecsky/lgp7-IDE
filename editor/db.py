"""The editor's own SQLite file: one per installation, in the directory the server runs from (git-ignored).

Created on start when missing. What should survive a restart lives here — today the LLM notes, the latest MAX_NOTES
kept (as in memory before). The shared view and the tab commands stay in memory only.
"""

import sqlite3
from pathlib import Path

from editor.settings import PROJECT_DIR

DB_FILE = PROJECT_DIR / 'lgp7-ide.db'

NOTE_COLUMNS = ('id', 'at', 'worktree', 'path', 'on', 'from_line', 'to_line', 'quote', 'text', 'reply')

SCHEMA = """
CREATE TABLE IF NOT EXISTS notes (
    "id" INTEGER PRIMARY KEY,
    "at" TEXT NOT NULL,
    "worktree" TEXT NOT NULL,
    "path" TEXT NOT NULL,
    "on" TEXT NOT NULL,
    "from_line" INTEGER,
    "to_line" INTEGER,
    "quote" TEXT,
    "text" TEXT NOT NULL,
    "reply" TEXT
);
CREATE INDEX IF NOT EXISTS notes_worktree ON notes ("worktree");
"""


def _columns() -> str:
    return ', '.join(f'"{column}"' for column in NOTE_COLUMNS)


class Store:
    """The installation's database. One connection, used only under the caller's lock (the Session's), so the
    threaded server never touches it unsynchronised."""

    def __init__(self, path: Path = DB_FILE):
        self.path = path
        self._db = sqlite3.connect(path, check_same_thread=False)
        with self._db:
            self._db.executescript(SCHEMA)
            # Databases from before a column existed get it added (CREATE TABLE IF NOT EXISTS alone won't).
            existing = {row[1] for row in self._db.execute('PRAGMA table_info(notes)')}
            for column, decl in (('reply', 'TEXT'),):
                if column not in existing:
                    self._db.execute(f'ALTER TABLE notes ADD COLUMN "{column}" {decl}')

    def load_notes(self, cap: int) -> list[dict]:
        """The latest `cap` notes, oldest first."""
        rows = self._db.execute(f'SELECT {_columns()} FROM notes ORDER BY "id" DESC LIMIT ?', (cap,)).fetchall()
        return [dict(zip(NOTE_COLUMNS, row)) for row in reversed(rows)]

    def max_id(self) -> int:
        row = self._db.execute('SELECT MAX("id") FROM notes').fetchone()
        return row[0] or 0

    def insert_note(self, note: dict, cap: int) -> None:
        """Add one note and drop what falls out of the latest `cap`."""
        with self._db:
            self._db.execute(
                f'INSERT INTO notes ({_columns()}) VALUES ({", ".join("?" * len(NOTE_COLUMNS))})',
                [note[column] for column in NOTE_COLUMNS],
            )
            self._db.execute('DELETE FROM notes WHERE "id" NOT IN (SELECT "id" FROM notes ORDER BY "id" DESC LIMIT ?)', (cap,))

    def update_note(self, note_id: int, text: str) -> None:
        with self._db:
            self._db.execute('UPDATE notes SET "text" = ? WHERE "id" = ?', (text, note_id))

    def update_reply(self, note_id: int, reply: str) -> None:
        with self._db:
            self._db.execute('UPDATE notes SET "reply" = ? WHERE "id" = ?', (reply, note_id))

    def delete_notes(self, ids: list[int] | None) -> None:
        """Remove the notes with these ids (all of them when None)."""
        with self._db:
            if ids is None:
                self._db.execute('DELETE FROM notes')
            else:
                self._db.execute(f'DELETE FROM notes WHERE "id" IN ({", ".join("?" * len(ids))})', ids)

    def close(self) -> None:
        self._db.close()
