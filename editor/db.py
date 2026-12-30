"""The editor's own SQLite file: one per installation, in the directory the server runs from (git-ignored).

Created on start when missing. What should survive a restart lives here — today the LLM notes, the latest MAX_NOTES
kept (as in memory before). The shared view and the tab commands stay in memory only.
"""

import json
import sqlite3
import time
from pathlib import Path

from editor import runbook
from editor.settings import PROJECT_DIR

DB_FILE = PROJECT_DIR / 'lgp7-ide.db'

NOTE_COLUMNS = ('id', 'at', 'worktree', 'path', 'on', 'from_line', 'to_line', 'quote', 'text', 'reply', 'title', 'steps', 'type', 'state', 'updated')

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
    "reply" TEXT,
    "title" TEXT,
    "steps" TEXT,
    "type" TEXT NOT NULL DEFAULT 'note',
    "state" TEXT NOT NULL DEFAULT 'open',
    "updated" TEXT
);
CREATE INDEX IF NOT EXISTS notes_worktree ON notes ("worktree");
CREATE TABLE IF NOT EXISTS agent_sessions (
    "worktree" TEXT PRIMARY KEY,
    "session_id" TEXT NOT NULL,
    "at" TEXT NOT NULL,
    "cost_total" REAL NOT NULL DEFAULT 0
);
-- The last few states of a note before each rewrite (edit / replace), so a lost edit can be recovered.
CREATE TABLE IF NOT EXISTS note_versions (
    "note_id" INTEGER NOT NULL,
    "at" TEXT NOT NULL,
    "title" TEXT,
    "text" TEXT,
    "steps" TEXT
);
-- A runbook note's terminal: the PTY lives in memory, so the row only says which id it had — after a restart
-- (or a kill on the Terminals page) the id is stale and the next attach spawns a fresh one.
CREATE TABLE IF NOT EXISTS note_vars (
    "note_id" INTEGER PRIMARY KEY,
    "values" TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS note_terms (
    "note_id" INTEGER PRIMARY KEY,
    "term_id" INTEGER NOT NULL,
    "at" TEXT NOT NULL
);
"""

# How many previous states of one note note_versions keeps.
VERSIONS_KEPT = 5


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
            for column, decl in (('reply', 'TEXT'), ('title', 'TEXT'), ('steps', 'TEXT'), ('type', 'TEXT'),
                                  ('state', "TEXT NOT NULL DEFAULT 'open'"), ('updated', 'TEXT')):
                if column not in existing:
                    self._db.execute(f'ALTER TABLE notes ADD COLUMN "{column}" {decl}')
            existing_sessions = {row[1] for row in self._db.execute('PRAGMA table_info(agent_sessions)')}
            if 'cost_total' not in existing_sessions:
                self._db.execute('ALTER TABLE agent_sessions ADD COLUMN "cost_total" REAL NOT NULL DEFAULT 0')

    def load_notes(self, cap: int) -> list[dict]:
        """The latest `cap` queue notes, oldest first, plus every non-queue note (runbook, context — those are
        never pruned by the cap); steps come back parsed. A runbook row from before the Markdown entity: its
        steps carried the content and its text was empty — the Markdown is serialized from them and the row
        rewritten, so `text` is always the entity and `steps` only the state."""
        rows = self._db.execute(
            f'SELECT {_columns()} FROM notes WHERE COALESCE("type", \'note\') != \'note\' OR "id" IN '
            f'(SELECT "id" FROM notes WHERE COALESCE("type", \'note\') = \'note\' ORDER BY "id" DESC LIMIT ?) '
            f'ORDER BY "id" DESC',
            (cap,),
        ).fetchall()
        notes = []
        for row in reversed(rows):
            note = dict(zip(NOTE_COLUMNS, row))
            note['steps'] = json.loads(note['steps']) if note['steps'] else None
            # rows from before the type column existed: a checklist is a runbook
            note['type'] = note['type'] or ('runbook' if note['steps'] else 'note')
            note['state'] = note['state'] or 'open'
            note['updated'] = note['updated'] or note['at']
            if note['type'] == 'runbook' and note['steps'] and not (note['text'] or '').strip():
                note['text'] = runbook.serialize(note.get('title') or '', note['steps'])
                note['steps'] = runbook.state_of(note['steps'])
                with self._db:
                    self._db.execute(
                        'UPDATE notes SET "text" = ?, "steps" = ? WHERE "id" = ?',
                        (note['text'], json.dumps(note['steps']), note['id']),
                    )
            notes.append(note)
        return notes

    def max_id(self) -> int:
        row = self._db.execute('SELECT MAX("id") FROM notes').fetchone()
        return row[0] or 0

    def _insert(self, note: dict) -> None:
        self._db.execute(
            f'INSERT INTO notes ({_columns()}) VALUES ({", ".join("?" * len(NOTE_COLUMNS))})',
            [json.dumps(note[column]) if column == 'steps' and note[column] is not None else note[column] for column in NOTE_COLUMNS],
        )

    def _prune(self, cap: int) -> list[int]:
        """Drop the queue notes that fall out of the latest `cap` (non-queue notes — runbook, context — are never
        pruned) and their note_terms rows; returns the dropped notes' terminal ids, so their PTYs can be killed."""
        dropped = [row[0] for row in self._db.execute(
            'SELECT "id" FROM notes WHERE COALESCE("type", \'note\') = \'note\' AND "id" NOT IN '
            '(SELECT "id" FROM notes WHERE COALESCE("type", \'note\') = \'note\' ORDER BY "id" DESC LIMIT ?)',
            (cap,),
        )]
        term_ids: list[int] = []
        if dropped:
            marks = ", ".join("?" * len(dropped))
            term_ids = [row[0] for row in self._db.execute(f'SELECT "term_id" FROM note_terms WHERE "note_id" IN ({marks})', dropped)]
            self._db.execute(f'DELETE FROM notes WHERE "id" IN ({marks})', dropped)
        self._db.execute('DELETE FROM note_terms WHERE "note_id" NOT IN (SELECT "id" FROM notes)')
        return term_ids

    def insert_note(self, note: dict, cap: int) -> list[int]:
        """Add one note and prune the queue to the latest `cap`; returns the term ids of the pruned notes."""
        with self._db:
            self._insert(note)
            return self._prune(cap)

    def replace_note(self, old_id: int, note: dict, cap: int) -> list[int]:
        """Swap one note for another in ONE transaction (a corrected runbook, a rewritten context): the old row
        is archived to note_versions, its terminal mapping moves to the new id, the new row is inserted and the queue
        pruned. A failure rolls all of it back — the old row survives exactly as it was. Returns the pruned notes'
        term ids."""
        with self._db:
            row = self._db.execute(f'SELECT {_columns()} FROM notes WHERE "id" = ?', (old_id,)).fetchone()
            if row is not None:
                # the old state is archived under the NEW id, so the note's history follows the note across replaces
                self._archive({**dict(zip(NOTE_COLUMNS, row)), 'id': note['id']})
                self._db.execute('DELETE FROM notes WHERE "id" = ?', (old_id,))
            self._insert(note)
            self._db.execute('UPDATE note_terms SET "note_id" = ? WHERE "note_id" = ?', (note['id'], old_id))
            return self._prune(cap)

    def _archive(self, note: dict) -> None:
        """One note's previous state to note_versions (a lost edit can be recovered); keeps the last VERSIONS_KEPT."""
        self._db.execute(
            'INSERT INTO note_versions ("note_id", "at", "title", "text", "steps") VALUES (?, ?, ?, ?, ?)',
            (note['id'], note.get('updated') or note.get('at'), note.get('title'), note.get('text'), note.get('steps')),
        )
        self._db.execute(
            'DELETE FROM note_versions WHERE "note_id" = ? AND "rowid" NOT IN '
            '(SELECT "rowid" FROM note_versions WHERE "note_id" = ? ORDER BY "rowid" DESC LIMIT ?)',
            (note['id'], note['id'], VERSIONS_KEPT),
        )

    def note_history(self, note_id: int) -> list[dict]:
        """The archived previous states of one note, newest first."""
        rows = self._db.execute(
            'SELECT "at", "title", "text", "steps" FROM note_versions WHERE "note_id" = ? ORDER BY "rowid" DESC LIMIT ?',
            (note_id, VERSIONS_KEPT),
        ).fetchall()
        return [{'at': row[0], 'title': row[1], 'text': row[2], 'steps': json.loads(row[3]) if row[3] else None} for row in rows]

    def update_note(self, note_id: int, text: str, title: str | None, steps: list | None, type: str = 'note',
                    state: str | None = None, updated: str | None = None) -> None:
        """Rewrite one note's row — one UPDATE in one transaction, so a failed write keeps the old row; the previous
        state is archived to note_versions first."""
        with self._db:
            row = self._db.execute(f'SELECT {_columns()} FROM notes WHERE "id" = ?', (note_id,)).fetchone()
            if row is not None:
                self._archive(dict(zip(NOTE_COLUMNS, row)))
            self._db.execute(
                'UPDATE notes SET "text" = ?, "title" = ?, "steps" = ?, "type" = ?, "state" = ?, "updated" = ? WHERE "id" = ?',
                (text, title, json.dumps(steps) if steps is not None else None, type,
                 state or 'open', updated or time.strftime('%Y-%m-%d %H:%M:%S'), note_id),
            )

    def set_note_state(self, note_id: int, state: str) -> None:
        """A context note's state (open/done), touched to now."""
        with self._db:
            self._db.execute(
                'UPDATE notes SET "state" = ?, "updated" = ? WHERE "id" = ?',
                (state, time.strftime('%Y-%m-%d %H:%M:%S'), note_id),
            )

    def update_reply(self, note_id: int, reply: str) -> None:
        with self._db:
            self._db.execute('UPDATE notes SET "reply" = ? WHERE "id" = ?', (reply, note_id))

    def delete_notes(self, ids: list[int] | None) -> None:
        """Remove the notes with these ids (all of them when None), and their note_terms/note_vars rows."""
        with self._db:
            if ids is None:
                self._db.execute('DELETE FROM notes')
                self._db.execute('DELETE FROM note_terms')
                self._db.execute('DELETE FROM note_vars')
            else:
                self._db.execute(f'DELETE FROM notes WHERE "id" IN ({", ".join("?" * len(ids))})', ids)
                self._db.execute(f'DELETE FROM note_terms WHERE "note_id" IN ({", ".join("?" * len(ids))})', ids)
                self._db.execute(f'DELETE FROM note_vars WHERE "note_id" IN ({", ".join("?" * len(ids))})', ids)

    # A runbook note's variable values (the vars: form's state; the Markdown itself is never rewritten for them)

    def note_vars(self, note_id: int) -> dict:
        row = self._db.execute('SELECT "values" FROM note_vars WHERE "note_id" = ?', (note_id,)).fetchone()
        return json.loads(row[0]) if row else {}

    def set_note_vars(self, note_id: int, values: dict) -> None:
        with self._db:
            self._db.execute(
                'INSERT INTO note_vars ("note_id", "values") VALUES (?, ?) '
                'ON CONFLICT("note_id") DO UPDATE SET "values" = excluded."values"',
                (note_id, json.dumps(values)),
            )

    # A runbook note's terminal (the PTY itself is in memory, editor/term.py)

    def note_term(self, note_id: int) -> int | None:
        row = self._db.execute('SELECT "term_id" FROM note_terms WHERE "note_id" = ?', (note_id,)).fetchone()
        return row[0] if row else None

    def set_note_term(self, note_id: int, term_id: int) -> None:
        with self._db:
            self._db.execute(
                'INSERT INTO note_terms ("note_id", "term_id", "at") VALUES (?, ?, ?) '
                'ON CONFLICT("note_id") DO UPDATE SET "term_id" = excluded."term_id", "at" = excluded."at"',
                (note_id, term_id, time.strftime('%Y-%m-%d %H:%M:%S')),
            )

    def clear_note_terms(self) -> None:
        """Drop every mapping — on server start they are all stale (the PTYs died with the old process, and their
        ids get reused by new terminals, so a stale row could alias the wrong one)."""
        with self._db:
            self._db.execute('DELETE FROM note_terms')

    def agent_session(self, worktree: str) -> str | None:
        """The harness session id last used for this worktree (follow-ups resume it), if any."""
        row = self._db.execute('SELECT "session_id" FROM agent_sessions WHERE "worktree" = ?', (worktree,)).fetchone()
        return row[0] if row else None

    def set_agent_session(self, worktree: str, session_id: str, cost: float = 0.0) -> None:
        """Keep the session id and add this run's cost to the session's total — unless the id changed (a fresh
        session), in which case the total starts over with it."""
        with self._db:
            self._db.execute(
                'INSERT INTO agent_sessions ("worktree", "session_id", "at", "cost_total") VALUES (?, ?, ?, ?) '
                'ON CONFLICT("worktree") DO UPDATE SET "session_id" = excluded."session_id", "at" = excluded."at", '
                '"cost_total" = CASE WHEN agent_sessions."session_id" = excluded."session_id" '
                'THEN agent_sessions."cost_total" + excluded."cost_total" ELSE excluded."cost_total" END',
                (worktree, session_id, time.strftime('%Y-%m-%d %H:%M:%S'), cost),
            )

    def agent_session_cost(self, worktree: str) -> float:
        """The stored session's total cost in dollars so far; 0 without a session."""
        row = self._db.execute('SELECT "cost_total" FROM agent_sessions WHERE "worktree" = ?', (worktree,)).fetchone()
        return float(row[0]) if row else 0.0

    def clear_agent_session(self, worktree: str) -> None:
        with self._db:
            self._db.execute('DELETE FROM agent_sessions WHERE "worktree" = ?', (worktree,))

    def close(self) -> None:
        self._db.close()
