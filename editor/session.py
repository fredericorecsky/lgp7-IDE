"""What clients share through the server.

- The view: the UI publishes its worktree, open tabs, active tab, selection and the text of tabs with unsaved
  changes, replacing what it published before. Other clients (the MCP client) read it. In memory only: gone when the
  editor stops.
- Notes: the user leaves a note on lines of a file, a file or the worktree for another client to read, and may edit
  or delete it; that client clears it. Every change tells the UI (a 'notes' command). Kept in the installation's
  database (editor/db.py), so a restart keeps them; without a store they stay in memory only. A note has a type: a
  plain 'note' is the queue (cleared when handled), a 'runbook' or 'context' is not — those are removed only from
  the UI, a context closing with its state (open/done) instead.
- Commands: another client asks the UI to open or close a tab; they are pushed to the page's one SSE stream
  (GET /api/stream, posted here to the bus). In memory only.
"""

import itertools
import threading
import time

from editor import runbook

COMMAND_WAIT_SEC = 25
MAX_COMMANDS = 100
MAX_NOTES = 200
# Hard limits so notes cannot bloat: per file, and per worktree for notes without a file.
MAX_NOTES_PER_FILE = 50
MAX_NOTES_PER_WORKTREE = 100
# The model's reply on a note is a short comment, not an essay.
MAX_REPLY = 500
# A note on code lines shows its reply inside the editor's narrow inline widget: keep it a short plain answer.
MAX_REPLY_CODE = 200
# A note's type: a plain 'note' (the queue — consumed and cleared), a 'runbook' — a Markdown entity (frontmatter
# type: ops.runbook) whose fenced code blocks are the steps' commands — or a 'context' — the state of the worktree,
# not a to-do: out of the queue, with a state (open/done) and an updated timestamp, never pruned by the note cap.
NOTE_TYPES = ('note', 'runbook', 'context')
NOTE_STATES = ('open', 'done')
# A runbook's hard limits (editor/runbook.py): the Markdown cap, the step count, each step's brief and command.
MAX_TITLE = 200
MAX_STEPS = runbook.MAX_STEPS
MAX_STEP_TEXT = runbook.MAX_STEP_TEXT
MAX_STEP_COMMAND = runbook.MAX_STEP_COMMAND
# A step's pasted result, or a reply on a note.
MAX_STEP_RESULT = 4000


def check_steps(steps, from_line) -> list[dict]:
    """Normalize and validate a checklist's steps; ValueError at the hard limits. A checklist is not on lines."""
    if from_line:
        raise ValueError('a checklist cannot be on lines — leave it on the file or the worktree')
    if not isinstance(steps, list) or not steps:
        raise ValueError('steps is a non-empty list')
    if len(steps) > MAX_STEPS:
        raise ValueError(f'a checklist has at most {MAX_STEPS} steps')
    out = []
    for step in steps:
        if not isinstance(step, dict):
            raise ValueError('each step is {text, command?, done?, result?}')
        text = str(step.get('text') or '').strip()
        if not text:
            raise ValueError('each step needs text')
        if len(text) > MAX_STEP_TEXT:
            raise ValueError(f'a step is at most {MAX_STEP_TEXT} characters')
        command = step.get('command')
        if command is not None:
            command = str(command)
            if len(command) > MAX_STEP_COMMAND:
                raise ValueError(f'a step command is at most {MAX_STEP_COMMAND} characters')
        result = step.get('result')
        if result is not None:
            result = str(result)
            if len(result) > MAX_STEP_RESULT:
                raise ValueError(f'a step result is at most {MAX_STEP_RESULT} characters')
        out.append({'text': text, 'command': command, 'done': bool(step.get('done')), 'result': result})
    return out


class Session:
    def __init__(self, store=None, bus=None):
        """store: an editor.db.Store, when the notes should survive a restart (loaded here, written on every
        change, all under this lock). Without one the notes are memory only. bus: an editor.bus.Bus, when commands
        are also posted to the page's one SSE stream (GET /api/stream) — the server always gives one."""
        self._lock = threading.Condition()
        self._bus = bus
        self._view: dict | None = None
        self._view_at: float | None = None
        self._store = store
        self._notes: list[dict] = store.load_notes(MAX_NOTES) if store else []
        self._note_ids = itertools.count(store.max_id() + 1 if store else 1)
        self._commands: list[dict] = []
        self._command_seq = 0
        self._mem_terms: dict[int, int] = {}  # note_id -> term_id, when there is no store
        self._mem_vars: dict[int, dict] = {}  # note_id -> variable values, when there is no store
        # Set by the server: called with (term ids, note ids) of removed notes, so their terminals (a runbook's
        # own PTY, mapped in the store's note_terms — and found by label when that mapping is gone) are killed
        # when the note goes away.
        self.on_notes_removed = None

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

    def add_note(self, note: dict, replace: int | None = None) -> int:
        """Add one note — a plain note, or a runbook (a Markdown entity: `markdown` with frontmatter type:
        ops.runbook, or structured `steps` + title, serialized to the same Markdown) — optionally replacing another
        note (replace: its id; a corrected plan replaces the old one as a whole). ValueError at the hard limits
        (MAX_NOTES_PER_FILE on one file, MAX_NOTES_PER_WORKTREE without a file, per worktree) so notes cannot bloat.
        A runbook's `text` is the Markdown; its `steps` are only the state ([{n, done, result}])."""
        note = dict(note)
        steps = check_steps(note['steps'], note.get('from_line')) if note.get('steps') else None
        markdown = note.pop('markdown', None)
        if markdown is not None and steps is not None:
            raise ValueError('give either markdown or steps, not both')
        title = note.get('title')
        if title and len(str(title)) > MAX_TITLE:
            raise ValueError(f'a title is at most {MAX_TITLE} characters')
        requested = note.get('type')
        if requested is not None and requested not in NOTE_TYPES:
            raise ValueError(f'a note\'s type is one of {NOTE_TYPES}')
        if requested == 'context' and (markdown is not None or steps is not None):
            raise ValueError('a context is plain text — not a runbook')
        state = None  # a runbook's step state; None for a plain note or context
        note_state = None  # a context's state (open/done)
        if markdown is not None:
            if note.get('from_line'):
                raise ValueError('a runbook cannot be on lines — leave it on the file or the worktree')
            if not runbook.is_runbook(markdown):
                raise ValueError(f'runbook markdown needs a frontmatter block with type: {runbook.RUNBOOK_TYPE}')
            parsed = runbook.parse(markdown)
            note_type = 'runbook'
            text = markdown.strip() + '\n'
            title = parsed['title'] or (str(title).strip() if title else None)
            state = runbook.state_of([{'done': False} for _ in parsed['steps']])
        elif steps is not None:
            if not (title or '').strip():
                raise ValueError('a runbook needs a title')
            if note.get('from_line'):
                raise ValueError('a runbook cannot be on lines — leave it on the file or the worktree')
            note_type = 'runbook'
            title = str(title).strip()
            text = runbook.serialize(title, steps)
            state = runbook.state_of(steps)
        else:
            if requested == 'runbook':
                raise ValueError('a runbook needs markdown (frontmatter type: ops.runbook) or steps')
            note_type = requested or 'note'
            text = note.get('text') or ''
            if note_type == 'context':
                if note.get('from_line'):
                    raise ValueError('a context is about the worktree or a file, not lines')
                if not text.strip():
                    raise ValueError('a context needs text')
                note_state = str(note.get('state') or 'open')
                if note_state not in NOTE_STATES:
                    raise ValueError(f'a context\'s state is one of {NOTE_STATES}')
            else:
                note_state = None
        if note_type == 'runbook' and not (title or '').strip():
            raise ValueError('a runbook needs a title (frontmatter title or a # heading)')
        with self._lock:
            # The per-file / per-worktree limits guard the queue (plain notes) only: a runbook or context never
            # counts toward them and a full queue never blocks one.
            if note_type == 'note':
                if note.get('path'):
                    count = sum(1 for n in self._notes if n['worktree'] == note['worktree'] and n['path'] == note['path']
                                and (n.get('type') or 'note') == 'note')
                    if count >= MAX_NOTES_PER_FILE:
                        raise ValueError(f'{note["path"]} already has {MAX_NOTES_PER_FILE} notes (the limit)')
                else:
                    count = sum(1 for n in self._notes if n['worktree'] == note['worktree'] and not n['path']
                                and (n.get('type') or 'note') == 'note')
                    if count >= MAX_NOTES_PER_WORKTREE:
                        raise ValueError(f'the worktree already has {MAX_NOTES_PER_WORKTREE} notes without a file (the limit)')
            note_id = next(self._note_ids)
            now = time.strftime('%Y-%m-%d %H:%M:%S')
            full = {'id': note_id, 'at': now, 'reply': None, 'title': None, 'steps': None, 'type': note_type, **note}
            full['text'] = text
            full['title'] = str(title).strip() if title else None
            full['steps'] = state  # a runbook's step state; None otherwise
            full['type'] = note_type
            full['state'] = note_state or 'open'
            full['updated'] = now
            # What the cap will drop once the new note is in (the queue only — runbooks and contexts never count).
            pool = [n for n in self._notes if n['id'] != replace] + [full]
            queued = [n for n in pool if (n.get('type') or 'note') == 'note']
            keep = {n['id'] for n in queued[-MAX_NOTES:]} | {n['id'] for n in pool if (n.get('type') or 'note') != 'note'}
            dropped = [n for n in self._notes if n['id'] != replace and n['id'] not in keep]
            # The store first, in one transaction: a replace archives the old row and moves its terminal mapping,
            # an insert just adds — and a failed write rolls back, so the old note (and this list) survives as it was.
            if self._store:
                if replace is not None:
                    term_ids = self._store.replace_note(replace, full, MAX_NOTES)
                else:
                    term_ids = self._store.insert_note(full, MAX_NOTES)
            else:
                term_ids = [self._mem_terms.pop(n['id']) for n in dropped if n['id'] in self._mem_terms]
                if replace is not None and replace in self._mem_terms:
                    self._mem_terms[note_id] = self._mem_terms.pop(replace)
            self._notes = [n for n in self._notes if n['id'] in keep]
            self._notes.append(full)
            if term_ids and self.on_notes_removed:
                self.on_notes_removed(term_ids, [n['id'] for n in dropped])
            self._notes_command(changed=[note_id], removed=[replace] if replace is not None else [])
            return note_id

    def edit_note(self, note_id: int, text: str, title: str | None = None, steps: list | None = None,
                  state: str | None = None) -> None:
        """A note's new text. For a runbook the new text is the new Markdown entity (steps, when given, are
        serialized to it); its stored state is kept for steps whose command is unchanged. `state` (open/done)
        is for context notes. KeyError when there is no such note (cleared meanwhile)."""
        with self._lock:
            note = next((note for note in self._notes if note['id'] == note_id), None)
            if note is None:
                raise KeyError(f'no note {note_id}')
            if note.get('type') == 'runbook' or steps is not None:
                if note.get('from_line'):
                    raise ValueError('a runbook cannot be on lines')
                if steps is not None:
                    checked = check_steps(steps, None)
                    title = str(title).strip() if title else (note.get('title') or '')
                    if not title:
                        raise ValueError('a runbook needs a title')
                    text = runbook.serialize(title, checked)
                    step_state = runbook.state_of(checked)
                else:
                    if not runbook.is_runbook(text):
                        raise ValueError(f'a runbook note stays a runbook (frontmatter type: {runbook.RUNBOOK_TYPE})')
                    parsed = runbook.parse(text)
                    old = self._merged_steps(note)
                    step_state = runbook.keep_state(old, parsed['steps'])
                    text = text.strip() + '\n'
                    if title is not None:
                        title = str(title).strip() or parsed['title']
                    else:
                        title = parsed['title'] or note.get('title')
                note['text'] = text
                note['title'] = title or None
                note['steps'] = step_state
                note['type'] = 'runbook'
            else:
                note['text'] = text
                if title is not None:
                    note['title'] = str(title).strip() or None
            if state is not None:
                if state not in NOTE_STATES:
                    raise ValueError(f'a note\'s state is one of {NOTE_STATES}')
                note['state'] = state
                note['updated'] = time.strftime('%Y-%m-%d %H:%M:%S')
            elif note['type'] != 'runbook':
                note['updated'] = time.strftime('%Y-%m-%d %H:%M:%S')
            if self._store:
                self._store.update_note(note_id, note['text'], note.get('title'), note.get('steps'),
                                        note.get('type') or 'note', note.get('state'), note.get('updated'))
            self._notes_command(changed=[note_id])

    def set_note_state(self, note_id: int, state: str) -> dict:
        """A context note's state (open/done) — how a context is closed without deleting it. Only contexts have
        one. KeyError when there is no such note."""
        if state not in NOTE_STATES:
            raise ValueError(f'a note\'s state is one of {NOTE_STATES}')
        with self._lock:
            note = next((n for n in self._notes if n['id'] == note_id), None)
            if note is None:
                raise KeyError(f'no note {note_id}')
            if (note.get('type') or 'note') != 'context':
                raise ValueError(f'note {note_id} is a {note.get("type") or "note"} — only a context has a state')
            note['state'] = state
            note['updated'] = time.strftime('%Y-%m-%d %H:%M:%S')
            if self._store:
                self._store.set_note_state(note_id, state)
            self._notes_command(changed=[note_id])
            return {'id': note_id, 'state': state, 'updated': note['updated']}

    def _merged_steps(self, note: dict) -> list[dict]:
        """A runbook note's steps as content + state: [{'text', 'command', 'done', 'result'}], in step order."""
        if note.get('type') != 'runbook' or not note.get('text'):
            return list(note.get('steps') or [])
        try:
            parsed = runbook.parse(note['text'])
        except ValueError:
            return list(note.get('steps') or [])
        return runbook.merge_state(parsed['steps'], note.get('steps'))

    def set_step(self, note_id: int, index: int, done: bool | None = None, result: str | None = None) -> dict:
        """One step of a runbook: tick it done and/or paste its result (1-based position among the Markdown's code
        blocks); the step back, content and state merged."""
        with self._lock:
            note = next((note for note in self._notes if note['id'] == note_id), None)
            if note is None:
                raise KeyError(f'no note {note_id}')
            content = runbook.parse(note['text'])['steps'] if note.get('type') == 'runbook' and note.get('text') else None
            if not content:
                raise ValueError(f'note {note_id} is not a runbook')
            if not 1 <= index <= len(content):
                raise ValueError(f'step {index} of {len(content)}')
            state = note.get('steps') or []
            while len(state) < len(content):
                state.append({'n': len(state) + 1, 'done': False, 'result': None})
            entry = state[index - 1]
            if done is not None:
                entry['done'] = bool(done)
            if result is not None:
                result = str(result)
                if len(result) > MAX_STEP_RESULT:
                    raise ValueError(f'a step result is at most {MAX_STEP_RESULT} characters')
                entry['result'] = result
            note['steps'] = state
            if self._store:
                self._store.update_note(note_id, note['text'], note.get('title'), note['steps'], note.get('type') or 'note')
            self._notes_command(changed=[note_id])
            return {'n': index, **content[index - 1], 'done': entry['done'], 'result': entry['result']}

    def reply_note(self, note_id: int, reply: str) -> None:
        """The model's own short comment on a note (the user cannot edit it); KeyError when there is no such note.
        ValueError when the reply is too long: MAX_REPLY_CODE on a note on code lines (its reply shows inside the
        code widget), MAX_REPLY otherwise."""
        with self._lock:
            note = next((note for note in self._notes if note['id'] == note_id), None)
            if note is None:
                raise KeyError(f'no note {note_id}')
            limit = MAX_REPLY_CODE if note.get('from_line') else MAX_REPLY
            if len(reply) > limit:
                raise ValueError(f'a reply is at most {limit} characters')
            note['reply'] = reply
            if self._store:
                self._store.update_reply(note_id, reply)
            self._notes_command(changed=[note_id])

    def _var_values(self, note_id: int) -> dict:
        if self._store:
            return self._store.note_vars(note_id)
        return self._mem_vars.get(note_id) or {}

    def set_note_vars(self, note_id: int, values: dict, save: bool = False) -> dict:
        """A runbook's variable values, kept with the note's state (the note_vars table) — not written into the
        Markdown, unless `save`: then the frontmatter's vars: block is rewritten with them ("save as defaults").
        Only declared names, within the caps. Returns the note in full."""
        with self._lock:
            note = next((n for n in self._notes if n['id'] == note_id), None)
            if note is None:
                raise KeyError(f'no note {note_id}')
            if note.get('type') != 'runbook' or not note.get('text'):
                raise ValueError(f'note {note_id} is not a runbook')
            declared = runbook.parse(note['text'])['vars']
            clean: dict[str, str] = {}
            for name, value in dict(values or {}).items():
                if name not in declared:
                    raise ValueError(f'{name} is not declared in the runbook\'s vars:')
                value = str(value)
                if len(value) > runbook.MAX_VAR_VALUE:
                    raise ValueError(f'a variable value is at most {runbook.MAX_VAR_VALUE} characters')
                clean[name] = value
            if save:
                note['text'] = runbook.set_vars(note['text'], {**declared, **clean})
                if self._store:
                    self._store.update_note(note_id, note['text'], note.get('title'), note.get('steps'),
                                            note.get('type') or 'note', note.get('state'), note.get('updated'))
            if self._store:
                self._store.set_note_vars(note_id, clean)
            else:
                self._mem_vars[note_id] = clean
            self._notes_command(changed=[note_id])
            return self._full(note)

    def _full(self, note: dict) -> dict:
        """One note as a client opening it sees it: a runbook with its steps merged (the Markdown's code blocks
        plus their stored state) and its variables — the declared vars, the stored values, and each step's command
        raw plus filled (missing names listed) — the one place the Markdown is parsed, and only for a note shown."""
        note = dict(note)
        if note.get('type') == 'runbook' and note.get('text'):
            try:
                parsed = runbook.parse(note['text'])
            except ValueError:
                parsed = None
            if parsed:
                note['title'] = parsed['title'] or note.get('title')
                note['vars'] = parsed['vars']
                stored = self._var_values(note['id'])
                # the effective values: the stored one over the frontmatter default; '' for an unset declared var
                effective = {name: (str(stored[name]) if stored.get(name) else (parsed['vars'][name] or ''))
                             for name in parsed['vars']}
                note['values'] = {name: value for name, value in effective.items() if value}
                steps = runbook.merge_state(parsed['steps'], note.get('steps'))
                for step in steps:
                    step['variables'] = runbook.variables_of(step['command'], parsed['vars'])
                    step['filled'], step['missing'] = runbook.fill(step['command'], effective)
                note['steps'] = steps
            else:
                note['steps'] = self._merged_steps(note)
        return note

    def notes(self) -> list[dict]:
        """Every note in full, oldest first (the runbooks' Markdown parsed and merged). For lists use summaries()."""
        with self._lock:
            return [self._full(note) for note in self._notes]

    def full_note(self, note_id: int) -> dict:
        """One note in full (parsed and merged); KeyError when there is no such note."""
        with self._lock:
            note = next((n for n in self._notes if n['id'] == note_id), None)
            if note is None:
                raise KeyError(f'no note {note_id}')
            return self._full(note)

    def summaries(self, types: tuple[str, ...] | None = None) -> list[dict]:
        """The light list clients iterate, oldest first: no full text (a 120-character preview) and no step
        results — a runbook's steps are just [{'n', 'done'}], counted from the stored state, so nothing is parsed.
        types: only these note types (None: all). Full notes come one at a time from full_note(id)."""
        with self._lock:
            out = []
            for note in self._notes:
                note_type = note.get('type') or 'note'
                if types is not None and note_type not in types:
                    continue
                summary = {key: note.get(key) for key in
                           ('id', 'at', 'worktree', 'path', 'on', 'from_line', 'to_line', 'title', 'state', 'updated', 'reply')}
                summary['type'] = note_type
                summary['steps'] = ([{'n': index + 1, 'done': bool(step.get('done'))} for index, step in enumerate(note['steps'])]
                                    if note.get('steps') else None)
                flat = ' '.join((note.get('text') or '').split())
                summary['preview'] = flat[:120] + ('…' if len(flat) > 120 else '')
                out.append(summary)
            return out

    def queue_summaries(self) -> list[dict]:
        """The queue (plain notes) as summaries — the fast list."""
        return self.summaries(types=('note',))

    def find_summary(self, note_id: int) -> dict | None:
        """One note's summary by id, whatever its worktree (a worktree that is gone still has reachable notes)."""
        return next((s for s in self.summaries() if s['id'] == note_id), None)

    def note_history(self, note_id: int) -> list[dict]:
        """The note's archived previous states (newest first); KeyError when there is no such note. Empty without
        a store."""
        with self._lock:
            if not any(n['id'] == note_id for n in self._notes):
                raise KeyError(f'no note {note_id}')
            return self._store.note_history(note_id) if self._store else []

    def _notes_command(self, changed: list[int] = (), removed: list[int] = ()) -> None:
        """Tell the UI which notes changed (by id and their `updated`), so it re-renders only those."""
        self.send_command({'action': 'notes', 'changed': list(changed), 'removed': list(removed)})

    def _drop(self, removed: list[dict]) -> None:
        """Caller holds the lock. Remove the notes, persist the removal, kill their terminals (a runbook's own
        PTY, via on_notes_removed — the note_terms rows go with them) and tell the UI."""
        self._notes = [note for note in self._notes if note not in removed]
        if self._store:
            term_ids = [t for t in (self._store.note_term(note['id']) for note in removed) if t]
            self._store.delete_notes([note['id'] for note in removed])
        else:
            term_ids = [self._mem_terms.pop(note['id']) for note in removed if note['id'] in self._mem_terms]
        self._notes_command(removed=[note['id'] for note in removed])
        if term_ids or removed:
            if self.on_notes_removed:
                # the note ids go along too: the server ends their terminals by label as well, so a lost
                # note_terms mapping (cleared at a restart) still finds the PTY
                self.on_notes_removed(term_ids, [note['id'] for note in removed])

    def clear_notes(self, ids: list[int] | None) -> int:
        """Remove queue notes: the ones with these ids, or — when None — every plain note (runbooks and contexts
        are not queue: they stay). How many were removed. Explicit ids of a non-queue note are refused, so a
        runbook or context is never deleted by a queue sweep — the UI removes those itself (delete_note)."""
        with self._lock:
            before = len(self._notes)
            if ids is None:
                removed = [note for note in self._notes if (note.get('type') or 'note') == 'note']
            else:
                removed = [note for note in self._notes if note['id'] in set(ids)]
                foreign = [note for note in removed if (note.get('type') or 'note') != 'note']
                if foreign:
                    raise ValueError(f'notes {[n["id"] for n in foreign]} are {foreign[0].get("type")}s, not queue notes — '
                                     'remove them from the UI, a context closes with its state instead (set_note_state)')
            if removed:
                self._drop(removed)
            return before - len(self._notes)

    def delete_note(self, note_id: int) -> None:
        """Remove one note by id, whatever its type — the UI's Delete, when the user asked for it. KeyError when
        there is no such note."""
        with self._lock:
            note = next((n for n in self._notes if n['id'] == note_id), None)
            if note is None:
                raise KeyError(f'no note {note_id}')
            self._drop([note])

    # A runbook note's terminal mapping (the PTY itself lives in editor/term.py); in memory when there is no store

    def note_term(self, note_id: int) -> int | None:
        with self._lock:
            if self._store:
                return self._store.note_term(note_id)
            return self._mem_terms.get(note_id)

    def set_note_term(self, note_id: int, term_id: int) -> None:
        with self._lock:
            if self._store:
                self._store.set_note_term(note_id, term_id)
            else:
                self._mem_terms[note_id] = term_id

    # Agent sessions (headless CLI runs started from the Agent CLI page)

    def agent_session(self, worktree: str) -> str | None:
        """The harness session id last used for this worktree; follow-up runs resume it. None without a store."""
        with self._lock:
            return self._store.agent_session(worktree) if self._store else None

    def set_agent_session(self, worktree: str, session_id: str, cost: float = 0.0) -> None:
        with self._lock:
            if self._store:
                self._store.set_agent_session(worktree, session_id, cost)

    def agent_session_cost(self, worktree: str) -> float:
        """The stored agent session's total cost in dollars so far (kept next to the session id); 0 without one."""
        with self._lock:
            return self._store.agent_session_cost(worktree) if self._store else 0.0

    def clear_agent_session(self, worktree: str) -> None:
        with self._lock:
            if self._store:
                self._store.clear_agent_session(worktree)

    # Commands for the UI

    def send_command(self, command: dict) -> int:
        with self._lock:
            self._command_seq += 1
            self._commands.append({'seq': self._command_seq, **command})
            del self._commands[:-MAX_COMMANDS]
            self._lock.notify_all()
            if self._bus is not None:
                self._bus.post({'kind': 'command', **command})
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
