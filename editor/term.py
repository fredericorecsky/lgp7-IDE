"""Terminals: a shell per tab, each in its own PTY on this machine (stdlib pty only, no dependencies).

The browser runs xterm.js (vendored, MIT) and talks plain JSON: input arrives base64-coded in a PUT body, output
comes back on the page's one SSE stream (GET /api/stream on the bus — one connection for all terminals and
commands, because HTTP/1.1 allows only six per host and a long poll per terminal would starve every other
request); the per-terminal GET /api/term/output stays as the resync path (a dropped chunk, or the view's open). Resize is a PUT with
cols/rows, applied to the PTY with TIOCSWINSZ (which also sends SIGWINCH to the shell, so tmux and vim redraw).

The server only ever listens on 127.0.0.1 and every /api request needs the X-Editor header, so a terminal is
reachable from this machine's browser and nothing else.

A terminal outlives its tab: closing the tab only detaches the browser from it (the shell keeps running). There
is one terminal per worktree folder — spawning for a folder that already has a running terminal returns that one,
so opening the terminal anywhere attaches to the same shell (multiplexing is tmux's job, run inside it). When the
shell exits, the next spawn starts a new one. The editor stopping kills them all.
"""

import base64
import fcntl
import itertools
import os
import platform
import pty
import re
import secrets
import select
import signal
import struct
import termios
import threading
import time
from pathlib import Path

OUTPUT_WAIT_SEC = 25  # how long a long-poll GET waits for new output, as COMMAND_WAIT_SEC for commands
READ_CHUNK = 65536
MAX_BUFFER = 4 * 1024 * 1024  # bytes kept for a client that stopped polling; older output is dropped

# The injected shell hooks (shell/<name>/, see _shell_argv_env) mark command boundaries with OSC 133 (A prompt
# start, C command start, D command finished + exit code) and OSC 7771 E (the command line, "ran as"), each carrying
# the terminal's nonce as the last ;-field. Every such mark is stripped from the client's stream — xterm does not
# need them — and marks without the right nonce are forged or another consumer's: stripped and ignored.
OSC_MARK = re.compile(rb'\x1b\](133|7771);([^\x07\x1b]*)(?:\x07|\x1b\\)')
OSC_PARTIAL = re.compile(rb'\x1b\][0-9]{0,4};?[^\x07\x1b]*(?:\x07|\x1b)?$')  # a mark not yet terminated at the read's end
MAX_CARRY = 4096  # a longer unterminated tail is not a mark: let it through
ANSI_CLEAN = re.compile(rb'\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[@-Z\\-_]')
RESULT_MAX_LINES = 200  # a captured command's result keeps its last lines…
RESULT_MAX_BYTES = 16 * 1024  # …and at most this many bytes

SHELL_HOOKS = Path(__file__).resolve().parent.parent / 'shell'


def _shell_argv_env(shell: str) -> tuple[list[str], dict[str, str]]:
    """The argv and extra env for a shell the editor integrates (zsh, bash): its rc comes from shell/<name>/,
    which sources the user's own dotfiles first and then emits the nonce'd marks. Any other shell runs as it is —
    pasting works, capture does not."""
    name = Path(shell).name
    if name == 'zsh':
        return [shell], {'ZDOTDIR': str(SHELL_HOOKS / 'zsh')}
    if name == 'bash':
        return [shell, '--rcfile', str(SHELL_HOOKS / 'bash' / 'rc')], {}
    return [shell], {}


def _feed_marks(term: 'Terminal', data: bytes) -> tuple[bytes, list[dict]]:
    """Split a PTY read into the bytes for the client and the OSC 133/7771 marks found in it. Every mark is
    stripped from the client's bytes; each event's `at` is the mark's end in the cleaned stream (marks may split
    across reads — the tail waits in term._carry)."""
    buf = term._carry + data
    term._carry = b''
    out = bytearray()
    events = []
    pos = 0
    while True:
        match = OSC_MARK.search(buf, pos)
        if match is None:
            partial = OSC_PARTIAL.search(buf, pos)
            cut = partial.start() if partial and len(buf) - partial.start() <= MAX_CARRY else len(buf)
            out += buf[pos:cut]
            term._carry = buf[cut:]
            break
        out += buf[pos:match.start()]
        events.append({'at': len(out), 'kind': match.group(1).decode(), 'payload': match.group(2)})
        pos = match.end()
    return bytes(out), events


def _parse_mark(term: 'Terminal', kind: str, payload: bytes) -> dict | None:
    """One OSC mark, valid only with this terminal's nonce as the last ;-field. {mark, arg?, command?}."""
    suffix = b';' + term.nonce.encode()
    if not payload.endswith(suffix):
        return None
    body = payload[:-len(suffix)]
    if kind == '133':
        parts = body.split(b';', 1)
        return {'mark': parts[0].decode(errors='replace'),
                'arg': parts[1].decode(errors='replace') if len(parts) > 1 else ''}
    if body.startswith(b'lgp7;E;'):
        return {'mark': 'E', 'command': body[len(b'lgp7;E;'):].decode('utf-8', errors='replace')}
    return None


def _clean_output(raw: bytes) -> str:
    """A captured command's screen text: ANSI codes gone, CR-overwrites (progress bars) collapsed to their last
    write, kept to the last RESULT_MAX_LINES lines / RESULT_MAX_BYTES."""
    text = ANSI_CLEAN.sub(b'', raw).decode('utf-8', errors='replace')
    text = text.replace('\r\n', '\n')  # CRLF is a line ending, not an overwrite
    text = '\n'.join(line.rsplit('\r', 1)[-1] for line in text.split('\n')).strip('\n')  # lone CR: a progress bar's rewrite
    lines = text.split('\n') if text else []
    note = ''
    if len(lines) > RESULT_MAX_LINES:
        note = f'({len(lines) - RESULT_MAX_LINES} lines cut above)\n'
        lines = lines[-RESULT_MAX_LINES:]
    body = '\n'.join(lines).encode('utf-8')
    if len(body) > RESULT_MAX_BYTES:
        body = body[-RESULT_MAX_BYTES:]
        note += '(cut to the last 16 KB)\n'
    return note + body.decode('utf-8', errors='ignore')


class Terminal:
    def __init__(self, term_id: int, pid: int, fd: int, cwd: Path, cols: int, rows: int, shared: bool = True, label: str | None = None, nonce: str = ''):
        self.id = term_id
        self.pid = pid
        self.fd = fd
        self.cwd = cwd
        self.cols = cols
        self.rows = rows
        self.shared = shared  # False for a fresh spawn: it is its own (a runbook's), never the worktree's one
        self.label = label  # what it is for, shown on the Terminals page ("note 22", "editor/ops.md")
        self.nonce = nonce  # every OSC 133/7771 mark this terminal's shell emits carries it; marks without it are stripped
        self.buffer = bytearray()  # output not yet read by the client, starting at `base`
        self.base = 0  # how many bytes were dropped from the front (buffer[0] is output byte `base`)
        self.alive = True
        self.thread: threading.Thread | None = None  # the reader, joined on close before its fd is closed
        self._carry = b''  # an OSC mark split across reads waits here for its terminator
        self._cmd: dict | None = None  # the command between a C and its D mark: {start, at, command}


class Terminals:
    def __init__(self, bus=None):
        """bus: an editor.bus.Bus the output and death of every terminal is posted to (the page's one SSE stream)."""
        self._lock = threading.Condition()
        self._bus = bus
        self._terms: dict[int, Terminal] = {}
        self._next_id = itertools.count(1)
        # A runbook file tab's terminal, keyed (worktree folder, path): it lives while the server runs, even
        # across worktree switches and tab closes; only an explicit kill ends it (then the next view re-spawns).
        self._file_terms: dict[tuple[str, str], int] = {}
        # A pasted runbook step linked to its terminal: the next command that finishes there (its D mark) is
        # captured as that step's result. term id -> {'command', 'note'/'worktree'+'path', 'step'}.
        self._pending_steps: dict[int, dict] = {}
        # Called (outside the lock) when a command finishes in a terminal: on_command(term_id, exit_code, text,
        # command, seconds, pending) — the API stores the step result and tells the page.
        self.on_command = None

    def spawn(self, cwd: Path, command: list[str] | None = None, cols: int = 80, rows: int = 24, fresh: bool = False, label: str | None = None) -> int:
        """The worktree folder's terminal: the one already running there, else a new shell (or `command`, for
        tests) in a PTY with cwd as its working directory. One terminal per folder — unless `fresh`: a new PTY
        of its own (a runbook's terminal, attached to its note), never shared. Returns its id."""
        with self._lock:
            if not fresh:
                for term in self._terms.values():
                    if term.alive and term.shared and term.cwd == cwd:
                        return term.id
        nonce = secrets.token_hex(8)  # this terminal's marks carry it; it goes into the shell's env only
        pid, fd = pty.fork()
        if pid == 0:  # the child: become the shell, in the worktree, with a terminal's environment
            try:
                os.chdir(cwd)
                env = {**os.environ, 'TERM': 'xterm-256color', 'COLORTERM': 'truecolor', 'LGP7_TERM_NONCE': nonce}
                if command is not None:
                    argv = command
                else:
                    argv, extra = _shell_argv_env(os.environ.get('SHELL') or '/bin/bash')
                    env.update(extra)
                os.execvpe(argv[0], argv, env)
            except Exception:
                os._exit(127)
        self._set_winsize(fd, cols, rows)
        with self._lock:
            if not fresh:
                for term in self._terms.values():  # another spawn won the race: keep one, drop the new child
                    if term.alive and term.shared and term.cwd == cwd:
                        try:
                            os.kill(pid, signal.SIGKILL)  # cannot be ignored, so the reap below cannot hang
                            os.waitpid(pid, 0)
                            os.close(fd)
                        except OSError:
                            pass
                        return term.id
            term_id = next(self._next_id)
            term = Terminal(term_id, pid, fd, cwd, cols, rows, shared=not fresh, label=label, nonce=nonce)
            self._terms[term_id] = term
        term.thread = threading.Thread(target=self._read_loop, args=(term,), daemon=True)
        term.thread.start()
        return term_id

    def alive(self, term_id: int, label: str | None = None) -> bool:
        """Whether that terminal exists and its shell still runs — and when `label` is given, that it is that one
        (a mapped id can be stale: after a restart, or when it was killed on the Terminals page)."""
        with self._lock:
            term = self._terms.get(term_id)
            return bool(term and term.alive and (label is None or term.label == label))

    def attach_file_term(self, cwd: Path, key: str, label: str) -> int:
        """A runbook file's terminal: the live one mapped to (folder, key), else a fresh PTY mapped to it.
        In-memory only — it lives while the server runs, not across restarts."""
        with self._lock:
            mapped = self._file_terms.get((str(cwd), key))
            term = mapped is not None and self._terms.get(mapped)
            if term and term.alive:
                return term.id
        term_id = self.spawn(cwd, fresh=True, label=label)
        with self._lock:
            self._file_terms[(str(cwd), key)] = term_id
        return term_id

    @staticmethod
    def _set_winsize(fd: int, cols: int, rows: int) -> None:
        fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack('HHHH', rows, cols, 0, 0))

    def _get(self, term_id: int) -> Terminal:
        with self._lock:
            term = self._terms.get(term_id)
        if term is None:
            raise KeyError(f'no terminal {term_id}')
        return term

    def _post(self, term: Terminal, data: bytes) -> None:
        """The output (or the death) of one terminal on the bus, as one event. Caller holds the lock, so the
        event's `at` matches the buffer it was appended to."""
        if self._bus is not None:
            self._bus.post({'kind': 'term', 'id': term.id, 'chunk': base64.b64encode(data).decode(),
                            'at': term.base + len(term.buffer), 'alive': term.alive})

    def _read_loop(self, term: Terminal) -> None:
        """Move PTY output into the buffer until the shell exits; then mark it dead. The OSC 133/7771 marks are
        taken out of the stream first (they never reach the client) and drive the command-output capture."""
        while True:
            try:
                ready, _, _ = select.select([term.fd], [], [], 0.5)
                data = os.read(term.fd, READ_CHUNK) if ready else None
            except OSError:
                data = b''  # the fd is gone (the terminal was killed): end the loop
            if data is None:
                continue
            dead = not data  # an empty read is EOF; a chunk that was all marks cleans to b'' but is not death
            clean, events = _feed_marks(term, data) if data else (b'', [])
            done = None
            with self._lock:
                pos0 = term.base + len(term.buffer)  # where this chunk's cleaned bytes start in the stream
                if clean:
                    term.buffer += clean
                    if len(term.buffer) > MAX_BUFFER:
                        dropped = len(term.buffer) - MAX_BUFFER
                        del term.buffer[:dropped]
                        term.base += dropped
                if dead:
                    term.alive = False
                    self._reap(term)
                for event in events:
                    mark = _parse_mark(term, event['kind'], event['payload'])
                    if mark is not None:
                        done = self._handle_mark(term, mark, pos0 + event['at']) or done
                self._post(term, clean)
                self._lock.notify_all()
            if done is not None:
                self._command_done(term, *done)  # outside the lock: the callback takes the session's
            if dead:
                break
        try:
            os.close(term.fd)
        except OSError:
            pass

    def _handle_mark(self, term: Terminal, mark: dict, at: int) -> tuple | None:
        """One valid mark at cleaned-stream position `at` (the caller holds the lock). C opens a command, E records
        its line ("ran as" — even when the user edited the pasted line), D closes it; on D returns the capture
        (exit_code, text, command, seconds) for _command_done."""
        if mark['mark'] == 'C':
            term._cmd = {'start': at, 'at': time.time(), 'command': None}
        elif mark['mark'] == 'E' and term._cmd is not None:
            term._cmd['command'] = mark.get('command')
        elif mark['mark'] == 'D' and term._cmd is not None:
            pending, term._cmd = term._cmd, None
            try:
                exit_code = int(mark.get('arg') or 0)
            except ValueError:
                exit_code = 0
            start = max(pending['start'], term.base)
            text = _clean_output(bytes(term.buffer[start - term.base:at - term.base]))
            command = pending['command']
            if command and text.startswith(command):
                # the PTY echoed the command line itself between C and the output: drop that echo
                text = text[len(command):].lstrip('\n')
            return exit_code, text, command, time.time() - pending['at']
        return None

    def _command_done(self, term: Terminal, exit_code: int, text: str, command: str | None, seconds: float) -> None:
        """A command finished in this terminal. With a pasted step linked to it, hand the capture to on_command
        (the API stores it as the step's result and tells the page)."""
        with self._lock:
            pending = self._pending_steps.pop(term.id, None)
        if self.on_command is not None:
            self.on_command(term.id, exit_code, text, command, seconds, pending)

    def link_step(self, term_id: int, command: str, note: int | None = None, step: int | None = None,
                  worktree: str | None = None, path: str | None = None, values: dict | None = None) -> None:
        """Link a pasted runbook step to its terminal: the next command that finishes there is captured as that
        step's result. `values` are the runbook variables the command was filled with (recorded in the result)."""
        term = self._get(term_id)
        if not term.alive:
            raise KeyError(f'terminal {term_id} is gone')
        with self._lock:
            self._pending_steps[term_id] = {'command': command, 'note': note, 'step': step,
                                            'worktree': worktree, 'path': path, 'values': values}

    def paste(self, term_id: int, text: str) -> None:
        """Bracketed-paste `text` into the terminal: one block — nothing runs until the user presses Enter (the
        editor never sends a newline)."""
        self.write(term_id, b'\x1b[200~' + text.encode('utf-8') + b'\x1b[201~')

    @staticmethod
    def _reap(term: Terminal, escalate: bool = False) -> None:
        """Wait for the child to exit. With escalate (close, after the SIGHUP): a short grace, then SIGKILL — a
        waitpid that blocks forever would freeze the caller (the lock is held on the reader's path)."""
        if escalate:
            deadline = time.time() + 2
            while time.time() < deadline:
                try:
                    done, _ = os.waitpid(term.pid, os.WNOHANG)
                except (ChildProcessError, OSError):
                    return  # already reaped (the reader thread got it)
                if done:
                    return
                time.sleep(0.05)
            try:
                os.kill(term.pid, signal.SIGKILL)
            except (ProcessLookupError, OSError):
                pass
        try:
            os.waitpid(term.pid, 0)
        except (ChildProcessError, OSError):
            pass

    def write(self, term_id: int, data: bytes) -> None:
        """Keystrokes from the browser, straight into the PTY."""
        term = self._get(term_id)
        if not term.alive:
            raise KeyError(f'terminal {term_id} is gone')
        os.write(term.fd, data)

    def output_after(self, term_id: int, after: int, wait_sec: float = OUTPUT_WAIT_SEC) -> dict:
        """The output after byte `after`, waiting up to `wait_sec` for some; `at` is where to ask next, `alive`
        whether the shell still runs. A dropped-from-the-front `after` is moved forward to the oldest kept."""
        term = self._get(term_id)
        with self._lock:
            self._lock.wait_for(lambda: len(term.buffer) + term.base > after or not term.alive, timeout=wait_sec)
            start = max(after, term.base)
            chunk = bytes(term.buffer[start - term.base:])
            return {'chunk': base64.b64encode(chunk).decode(), 'at': term.base + len(term.buffer), 'alive': term.alive}

    def resize(self, term_id: int, cols: int, rows: int) -> None:
        term = self._get(term_id)
        if term.alive:
            cols, rows = max(2, cols), max(2, rows)
            self._set_winsize(term.fd, cols, rows)
            with self._lock:
                term.cols, term.rows = cols, rows

    def list(self) -> list[dict]:
        """Every terminal, oldest first (at most one per worktree folder while its shell runs)."""
        with self._lock:
            return [self._facts(term) for term in self._terms.values()]

    def info(self, term_id: int) -> dict:
        """One terminal's connection facts, for its tab's Info view: id, pid, cwd, alive, size, the environment
        the shell runs with, and the machine."""
        term = self._get(term_id)
        with self._lock:
            facts = self._facts(term)
        facts['env'] = {key: os.environ.get(key, '') for key in ('SHELL', 'TERM', 'COLORTERM', 'LANG')}
        facts['env']['TERM'] = 'xterm-256color'
        facts['env']['COLORTERM'] = 'truecolor'
        facts['os'] = platform.platform()
        facts['python'] = platform.python_version()
        return facts

    @staticmethod
    def _facts(term: Terminal) -> dict:
        facts = {'id': term.id, 'pid': term.pid, 'cwd': str(term.cwd), 'alive': term.alive, 'cols': term.cols, 'rows': term.rows}
        if term.label:
            facts['label'] = term.label
        return facts

    def close(self, term_id: int) -> None:
        """Kill the shell and drop the terminal; waiting pollers wake with alive=false. The reader thread is
        joined before its fd is closed, so the fd number is never reused while the thread still selects on it."""
        with self._lock:
            term = self._terms.pop(term_id, None)
            if term is None:
                return
            term.alive = False
            for key, mapped in list(self._file_terms.items()):  # a killed file terminal re-spawns on the next view
                if mapped == term_id:
                    del self._file_terms[key]
            self._post(term, b'')
            self._lock.notify_all()
        try:
            os.kill(term.pid, signal.SIGHUP)
        except (ProcessLookupError, OSError):
            pass
        self._reap(term, escalate=True)
        if term.thread is not None:
            term.thread.join(timeout=3)
        try:
            os.close(term.fd)
        except OSError:
            pass

    def close_by_label(self, label: str) -> int:
        """Kill every live terminal with this label (a runbook note's terminal is labeled `note <id>`, so a
        removed note finds its PTY even when the note_terms mapping row is gone). How many were killed."""
        with self._lock:
            ids = [t.id for t in self._terms.values() if t.alive and t.label == label]
        for term_id in ids:
            self.close(term_id)
        return len(ids)

    def close_all(self) -> None:
        for term_id in list(self._terms):
            self.close(term_id)
