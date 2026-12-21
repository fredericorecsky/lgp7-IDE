"""Terminals: a shell per tab, each in its own PTY on this machine (stdlib pty only, no dependencies).

The browser runs xterm.js (vendored, MIT) and talks plain JSON: input arrives base64-coded in a PUT body, output
is a long-poll GET on the terminal's buffer — the same pattern as the session's commands. Resize is a PUT with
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
import select
import signal
import struct
import termios
import threading
from pathlib import Path

OUTPUT_WAIT_SEC = 25  # how long a long-poll GET waits for new output, as COMMAND_WAIT_SEC for commands
READ_CHUNK = 65536
MAX_BUFFER = 4 * 1024 * 1024  # bytes kept for a client that stopped polling; older output is dropped


class Terminal:
    def __init__(self, term_id: int, pid: int, fd: int, cwd: Path, cols: int, rows: int):
        self.id = term_id
        self.pid = pid
        self.fd = fd
        self.cwd = cwd
        self.cols = cols
        self.rows = rows
        self.buffer = bytearray()  # output not yet read by the client, starting at `base`
        self.base = 0  # how many bytes were dropped from the front (buffer[0] is output byte `base`)
        self.alive = True
        self.thread: threading.Thread | None = None  # the reader, joined on close before its fd is closed


class Terminals:
    def __init__(self):
        self._lock = threading.Condition()
        self._terms: dict[int, Terminal] = {}
        self._next_id = itertools.count(1)

    def spawn(self, cwd: Path, command: list[str] | None = None, cols: int = 80, rows: int = 24) -> int:
        """The worktree folder's terminal: the one already running there, else a new shell (or `command`, for
        tests) in a PTY with cwd as its working directory. One terminal per folder: its id."""
        with self._lock:
            for term in self._terms.values():
                if term.alive and term.cwd == cwd:
                    return term.id
        pid, fd = pty.fork()
        if pid == 0:  # the child: become the shell, in the worktree, with a terminal's environment
            try:
                os.chdir(cwd)
                env = {**os.environ, 'TERM': 'xterm-256color', 'COLORTERM': 'truecolor'}
                argv = command or [os.environ.get('SHELL') or '/bin/bash']
                os.execvpe(argv[0], argv, env)
            except Exception:
                os._exit(127)
        self._set_winsize(fd, cols, rows)
        with self._lock:
            for term in self._terms.values():  # another spawn won the race: keep one, drop the new child
                if term.alive and term.cwd == cwd:
                    try:
                        os.kill(pid, signal.SIGKILL)  # cannot be ignored, so the reap below cannot hang
                        os.waitpid(pid, 0)
                        os.close(fd)
                    except OSError:
                        pass
                    return term.id
            term_id = next(self._next_id)
            term = Terminal(term_id, pid, fd, cwd, cols, rows)
            self._terms[term_id] = term
        term.thread = threading.Thread(target=self._read_loop, args=(term,), daemon=True)
        term.thread.start()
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

    def _read_loop(self, term: Terminal) -> None:
        """Move PTY output into the buffer until the shell exits; then mark it dead."""
        while True:
            try:
                ready, _, _ = select.select([term.fd], [], [], 0.5)
                data = os.read(term.fd, READ_CHUNK) if ready else None
            except OSError:
                data = b''  # the fd is gone (the terminal was killed): end the loop
            if data is None:
                continue
            with self._lock:
                if data:
                    term.buffer += data
                    if len(term.buffer) > MAX_BUFFER:
                        dropped = len(term.buffer) - MAX_BUFFER
                        del term.buffer[:dropped]
                        term.base += dropped
                else:
                    term.alive = False
                    self._reap(term)
                self._lock.notify_all()
            if not data:
                break
        try:
            os.close(term.fd)
        except OSError:
            pass

    @staticmethod
    def _reap(term: Terminal) -> None:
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
        return {'id': term.id, 'pid': term.pid, 'cwd': str(term.cwd), 'alive': term.alive, 'cols': term.cols, 'rows': term.rows}

    def close(self, term_id: int) -> None:
        """Kill the shell and drop the terminal; waiting pollers wake with alive=false. The reader thread is
        joined before its fd is closed, so the fd number is never reused while the thread still selects on it."""
        with self._lock:
            term = self._terms.pop(term_id, None)
            if term is None:
                return
            term.alive = False
            self._lock.notify_all()
        try:
            os.kill(term.pid, signal.SIGHUP)
        except (ProcessLookupError, OSError):
            pass
        self._reap(term)
        if term.thread is not None:
            term.thread.join(timeout=3)
        try:
            os.close(term.fd)
        except OSError:
            pass

    def close_all(self) -> None:
        for term_id in list(self._terms):
            self.close(term_id)
