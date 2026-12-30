"""The bus: one publish/subscribe for everything the server pushes to a UI page — terminal output and death
(editor/term.py) and session commands (editor/session.py) — carried by ONE server-sent events stream per page
(GET /api/stream, a thread per open stream on the ThreadingHTTPServer).

HTTP/1.1 gives a browser six connections per host, and this server is plain HTTP/1.1: a long poll per open
terminal (plus the command channel) would take all six slots and queue every other request — open a file, save,
list notes, a keystroke round-trip — behind a 25 s wait. Hence one stream for everything.

Nothing is buffered: post() hands the event to every open stream at once. A page that connects later gets only
future events — a term view fetches its own tail of the output buffer with GET /api/term/output when it opens, and
if a stream misses a chunk (a full queue drops the oldest), the view notices via the event's `at` and resyncs the
same way. Each subscriber queue is bounded, so a dead client (detected at the next ping write) cannot grow
memory without limit.
"""

import itertools
import queue
import threading

STREAM_PING_SEC = 20  # an SSE comment every so often, so a dead client is noticed on the next write
MAX_QUEUED_EVENTS = 1024  # per open stream; when full, the oldest is dropped (the client resyncs on the gap)


class Bus:
    def __init__(self):
        self._lock = threading.Lock()
        self._subs: dict[int, queue.Queue] = {}
        self._next = itertools.count(1)

    def subscribe(self) -> tuple[int, 'queue.Queue[dict]']:
        """A new subscriber: its id and its queue. The stream handler gets events from the queue."""
        q: queue.Queue = queue.Queue(maxsize=MAX_QUEUED_EVENTS)
        with self._lock:
            sub_id = next(self._next)
            self._subs[sub_id] = q
        return sub_id, q

    def unsubscribe(self, sub_id: int) -> None:
        with self._lock:
            self._subs.pop(sub_id, None)

    def post(self, event: dict) -> None:
        """One event to every open stream. When a queue is full, drop its oldest (the client resyncs the gap)."""
        with self._lock:
            subs = list(self._subs.values())
        for q in subs:
            try:
                q.put_nowait(event)
            except queue.Full:
                try:
                    q.get_nowait()
                except queue.Empty:
                    pass
                q.put_nowait(event)
