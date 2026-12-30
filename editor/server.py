"""The HTTP layer: listens on 127.0.0.1, checks every request, routes it to the API, sets security headers."""

import hmac
import json
import logging
import mimetypes
import queue
import subprocess
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

from editor import api, mcp
from editor.db import Store
from editor.bus import Bus
from editor.files import NotText, VersionConflict
from editor.git import GitError
from editor.paths import PathRefused, resolve_in
from editor.plugins import Plugins
from editor.session import Session
from editor.term import Terminals
from editor.settings import HOST, PROJECT_DIR, Settings, configured, mcp_token
from editor.worktrees import Worktrees

logger = logging.getLogger(__name__)

STATIC_DIR = PROJECT_DIR / 'static'
# The app itself: our own scripts and styles only, nothing inline, nothing from another host.
APP_CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; img-src 'self' data:; media-src 'self'; "
    "frame-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)
# A raw file: no scripts at all, framed only by the app.
CONTENT_CSP = "default-src 'none'; img-src 'self'; style-src 'self'; media-src 'self'; sandbox; frame-ancestors 'self'"
# A Markdown preview: sandboxed without an origin, only the page's own nonce'd scripts (links, Mermaid), inline
# styles (Mermaid draws with them), no connections of any kind, framed only by the app. Images load from the app's
# own origin ({origin}, from the request's Host) or data: — the sandboxed frame's origin is opaque, so 'self' would
# not match.
PREVIEW_CSP = (
    "default-src 'none'; script-src 'nonce-{nonce}'; style-src 'unsafe-inline'; img-src data: {origin}; "
    "base-uri 'none'; form-action 'none'; sandbox allow-scripts; frame-ancestors 'self'"
)
# Chrome will not show a PDF under a sandboxing CSP; its viewer runs no page scripts either way.
PDF_CSP = "default-src 'none'; frame-ancestors 'self'"
ALLOWED_FETCH_SITES = {'same-origin', 'none'}

JSON_ROUTES = {
    ('GET', '/api/worktrees'): api.get_worktrees,
    ('GET', '/api/tree'): api.get_tree,
    ('GET', '/api/status'): api.get_status,
    ('GET', '/api/file'): api.get_file,
    ('GET', '/api/diff'): api.get_diff,
    ('PUT', '/api/stage'): api.put_stage,
    ('PUT', '/api/stage-tracked'): api.put_stage_tracked,
    ('PUT', '/api/stage-all'): api.put_stage_all,
    ('PUT', '/api/revert'): api.put_revert,
    ('PUT', '/api/stash'): api.put_stash,
    ('PUT', '/api/git-rm'): api.put_git_rm,
    ('PUT', '/api/git-ignore'): api.put_git_ignore,
    ('PUT', '/api/git-mv'): api.put_git_mv,
    ('GET', '/api/worktree'): api.get_worktree,
    ('PUT', '/api/new-folder'): api.put_new_folder,
    ('PUT', '/api/note-delete'): api.put_note_delete,
    ('PUT', '/api/delete'): api.put_delete,
    ('GET', '/api/notes'): api.get_notes,
    ('GET', '/api/note'): api.get_note,
    ('GET', '/api/commands'): api.get_commands,
    ('GET', '/api/problems'): api.get_problems,
    ('GET', '/api/plugins'): api.get_plugins,
    ('GET', '/api/doc'): api.get_doc,
    ('GET', '/api/appearance'): api.get_appearance,
    ('GET', '/api/agent-settings'): api.get_agent_settings,
    ('GET', '/api/shortcuts'): api.get_shortcuts,
    ('GET', '/api/term/output'): api.get_term_output,
    ('GET', '/api/terms'): api.get_terms,
    ('GET', '/api/term/info'): api.get_term_info,
    ('GET', '/api/setup'): api.get_setup,
    ('GET', '/api/setup/folders'): api.get_setup_folders,
    ('GET', '/api/blame'): api.get_blame,
    ('GET', '/api/file-info'): api.get_file_info,
    ('GET', '/api/table'): api.get_table,
    ('GET', '/api/actions'): api.get_actions,
}
# Writes that carry a JSON body.
BODY_ROUTES = {
    ('PUT', '/api/file'): api.put_file,
    ('PUT', '/api/new-file'): api.put_new_file,
    ('PUT', '/api/changed'): api.put_changed,
    ('PUT', '/api/action'): api.put_action,
    ('PUT', '/api/appearance'): api.put_appearance,
    ('PUT', '/api/agent-settings'): api.put_agent_settings,
    ('PUT', '/api/shortcut'): api.put_shortcut,
    ('PUT', '/api/worktree-shortcut'): api.put_worktree_shortcut,
    ('PUT', '/api/term'): api.put_term,
    ('PUT', '/api/note-term'): api.put_note_term,
    ('PUT', '/api/file-term'): api.put_file_term,
    ('PUT', '/api/term/input'): api.put_term_input,
    ('PUT', '/api/term/paste'): api.put_term_paste,
    ('PUT', '/api/term/resize'): api.put_term_resize,
    ('PUT', '/api/term/kill'): api.put_term_kill,
    ('PUT', '/api/setup'): api.put_setup,
    ('PUT', '/api/plugins'): api.put_plugins,
    ('PUT', '/api/root'): api.put_root,
    ('PUT', '/api/commit'): api.put_commit,
    ('PUT', '/api/view'): api.put_view,
    ('PUT', '/api/notes'): api.put_note,
    ('PUT', '/api/note'): api.put_note_edit,
    ('PUT', '/api/note-state'): api.put_note_state,
    ('PUT', '/api/note-step'): api.put_note_step,
    ('PUT', '/api/note-vars'): api.put_note_vars,
    ('POST', '/api/agent/run'): api.post_agent_run,
    ('POST', '/api/agent/reset'): api.post_agent_reset,
    ('PUT', '/api/agent/approve'): api.put_agent_approve,
}
ERROR_STATUS = {
    PathRefused: HTTPStatus.FORBIDDEN,
    FileNotFoundError: HTTPStatus.NOT_FOUND,
    NotText: HTTPStatus.UNSUPPORTED_MEDIA_TYPE,
    VersionConflict: HTTPStatus.CONFLICT,
    api.SaveRefused: HTTPStatus.UNPROCESSABLE_ENTITY,
    FileExistsError: HTTPStatus.CONFLICT,
    subprocess.TimeoutExpired: HTTPStatus.GATEWAY_TIMEOUT,
    KeyError: HTTPStatus.BAD_REQUEST,
    GitError: HTTPStatus.BAD_GATEWAY,
    IsADirectoryError: HTTPStatus.BAD_REQUEST,
    json.JSONDecodeError: HTTPStatus.BAD_REQUEST,
    ValueError: HTTPStatus.BAD_REQUEST,
}


class Handler(BaseHTTPRequestHandler):
    context: api.Context  # set by serve()
    server_version = 'editor'
    sys_version = ''

    def do_GET(self) -> None:
        self._handle('GET')

    def do_PUT(self) -> None:
        self._handle('PUT')

    def do_POST(self) -> None:
        self._handle('POST')

    def log_message(self, format: str, *args) -> None:  # noqa: A002 - BaseHTTPRequestHandler's signature
        logger.info('%s %s', self.address_string(), format % args)

    def _handle(self, method: str) -> None:
        url = urlsplit(self.path)
        params = dict(parse_qsl(url.query))
        refusal = self._refusal(method, url.path)
        if refusal:
            self._send_error(HTTPStatus.FORBIDDEN, refusal)
            return
        try:
            self._route(method, url.path, params)
        except tuple(ERROR_STATUS) as error:
            status = next(code for kind, code in ERROR_STATUS.items() if isinstance(error, kind))
            self._send_error(status, str(error), getattr(error, 'details', None))

    def _refusal(self, method: str, path: str) -> str | None:
        """Why this request is refused, or None. Every request, before any routing."""
        port = self.context.settings.port
        own = {f'{HOST}:{port}', f'localhost:{port}'}
        if self.headers.get('Host') not in own:
            return 'unexpected host'
        if path == '/mcp':
            return self._mcp_refusal()
        origin = self.headers.get('Origin')
        # A sandboxed preview frame has an opaque origin: its image requests to /raw arrive as cross-site with no
        # (or a null) Origin. GET /raw is reachable by a plain top-level visit anyway, so allowing it adds no read.
        raw_from_frame = method == 'GET' and path == '/raw' and origin in (None, 'null')
        if origin is not None and origin != 'null' and origin.removeprefix('http://') not in own:
            return 'unexpected origin'
        fetch_site = self.headers.get('Sec-Fetch-Site', 'none')
        if fetch_site not in ALLOWED_FETCH_SITES and not (raw_from_frame and fetch_site == 'cross-site'):
            return 'cross-site request'
        if (path.startswith('/api/') or method != 'GET') and self.headers.get('X-Editor') != '1':
            return 'missing X-Editor header'
        return None

    def _mcp_refusal(self) -> str | None:
        """/mcp is for MCP clients, not browsers: no Origin or fetch site, and the bearer token."""
        if self.headers.get('Origin') is not None or self.headers.get('Sec-Fetch-Site') is not None:
            return 'browsers may not call /mcp'
        token = self.context.mcp_token
        if not token or not hmac.compare_digest(self.headers.get('Authorization', ''), f'Bearer {token}'):
            return 'missing or wrong MCP token'
        return None

    def _route(self, method: str, path: str, params: dict) -> None:
        if (method, path) == ('GET', '/api/stream'):
            self._send_event_stream()  # one SSE stream per page: all terminal output and commands, pushed
            return
        if (method, path) in JSON_ROUTES:
            self._send_json(JSON_ROUTES[method, path](self.context, params))
        elif (method, path) in BODY_ROUTES:
            self._send_json(BODY_ROUTES[method, path](self.context, params, self._read_json_body()))
        elif (method, path) == ('POST', '/mcp'):
            answer = mcp.handle(self.context, self._read_json_body())
            if answer is None:
                self._send(HTTPStatus.ACCEPTED, b'', 'application/json', APP_CSP)
            else:
                self._send_json(answer)
        elif path == '/mcp':
            self._send_error(HTTPStatus.METHOD_NOT_ALLOWED, 'POST only: no event stream')
        elif (method, path) == ('GET', '/raw'):
            data, content_type = api.get_raw(self.context, params)
            # cross-origin, so the sandboxed preview frame (opaque origin) may embed the file; a top-level visit
            # reaches /raw anyway, so this allows no new read.
            self._send(HTTPStatus.OK, data, content_type, PDF_CSP if content_type == 'application/pdf' else CONTENT_CSP,
                       corp='cross-origin')
        elif (method, path) == ('GET', '/preview/markdown'):
            page = api.get_markdown_preview(self.context, params)
            origin = f'http://{self.headers["Host"]}'
            self._send(HTTPStatus.OK, page.html.encode(), 'text/html; charset=utf-8',
                       PREVIEW_CSP.format(nonce=page.nonce, origin=origin))
        elif method == 'GET' and (path == '/' or path.startswith('/static/')):
            self._send_static('index.html' if path == '/' else path.removeprefix('/static/'))
        else:
            self._send_error(HTTPStatus.NOT_FOUND, 'no such route')

    def _send_event_stream(self) -> None:
        """GET /api/stream: one server-sent events stream per page, holding this handler thread for as long as the
        page is open (ThreadingHTTPServer). Every bus event is written as a `data:` frame the moment it is posted;
        a `: ping` comment every STREAM_PING_SEC keeps the connection alive and notices a gone client on the next
        write. The X-Editor header was already checked. Connection: close — the stream is the whole response."""
        from editor.bus import STREAM_PING_SEC
        bus = self.context.bus
        sub_id, events = bus.subscribe()
        try:
            self.send_response(HTTPStatus.OK)
            self.send_header('Content-Type', 'text/event-stream; charset=utf-8')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Connection', 'close')
            self.end_headers()
            while True:
                try:
                    event = events.get(timeout=STREAM_PING_SEC)
                except queue.Empty:
                    self.wfile.write(b': ping\n\n')
                else:
                    self.wfile.write(b'data: ' + json.dumps(event).encode() + b'\n\n')
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass  # the page went away (window closed, editor stopped): unsubscribe and end the stream
        finally:
            bus.unsubscribe(sub_id)
            self.close_connection = True

    def _read_json_body(self) -> dict:
        length = int(self.headers.get('Content-Length', '0'))
        if length > self.context.settings.max_text_bytes * 2:
            raise NotText('request body too large')
        return json.loads(self.rfile.read(length))

    def _send_static(self, relative: str) -> None:
        path = resolve_in(STATIC_DIR, relative)
        if not path.is_file():
            raise FileNotFoundError(relative)
        content_type = mimetypes.guess_type(path.name)[0] or 'application/octet-stream'
        if content_type.startswith('text/') or content_type == 'application/javascript':
            content_type += '; charset=utf-8'
        self._send(HTTPStatus.OK, path.read_bytes(), content_type, APP_CSP)

    def _send_json(self, payload: dict) -> None:
        self._send(HTTPStatus.OK, json.dumps(payload).encode(), 'application/json', APP_CSP)

    def _send_error(self, status: HTTPStatus, message: str, details: dict | None = None) -> None:
        self._send(status, json.dumps({'error': message, **(details or {})}).encode(), 'application/json', APP_CSP)

    def _send(self, status: HTTPStatus, data: bytes, content_type: str, csp: str, corp: str = 'same-origin') -> None:
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Content-Security-Policy', csp)
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Cross-Origin-Resource-Policy', corp)
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(data)


def serve(settings: Settings) -> None:
    """Find the worktrees, then listen on 127.0.0.1 until stopped."""
    # First run (no settings.user.toml): nothing is searched until the page's setup chooses a folder.
    root = settings.root if configured() else None
    worktrees = Worktrees(root, settings.max_depth, settings.exclude, settings.directories)
    store = Store()
    store.clear_note_terms()  # PTYs died with the last process; their ids get reused, so the mappings are stale
    bus = Bus()  # the page's one SSE stream (GET /api/stream) carries terminal output and commands
    session = Session(store=store, bus=bus)

    def on_change(file):
        # The UI learns it on its command channel and fetches what changed.
        if file is None:
            session.send_command({'action': 'plugins'})
        else:
            session.send_command({'action': 'problems', 'worktree': file.worktree, 'path': file.path})

    def on_handled(event):
        # The UI's unsaved text has been checked: its tab leaves the waiting state.
        if event.name == 'file.changed':
            session.send_command({'action': 'checked', 'worktree': event.file.worktree, 'path': event.file.path})

    def on_worktree_change(worktree):
        session.send_command({'action': 'worktree', 'worktree': worktree})

    def on_notify(plugin, text):
        session.send_command({'action': 'notify', 'title': plugin, 'text': text})

    plugins = Plugins(
        settings.plugins, settings.plugin_settings, settings.hook_timeout_sec, on_change,
        on_handled=on_handled, on_worktree_change=on_worktree_change, on_notify=on_notify,
    )
    terms = Terminals(bus=bus)

    # A removed note takes its terminal with it (a runbook's own PTY, mapped in note_terms — and found by its
    # label when that mapping is gone, e.g. cleared at a restart while the PTY lived on).
    def kill_note_terms(term_ids, note_ids=()):
        for term_id in term_ids:
            if terms.alive(term_id):
                terms.close(term_id)
        for note_id in note_ids:
            terms.close_by_label(f'note {note_id}')

    session.on_notes_removed = kill_note_terms
    Handler.context = api.Context(settings=settings, worktrees=worktrees, session=session, mcp_token=mcp_token(), plugins=plugins, terms=terms, bus=bus)
    # A terminal command finished (OSC 133 D): with a pasted runbook step linked, store its output as the step's
    # result and tell the page.
    terms.on_command = lambda term_id, exit_code, text, command, seconds, pending: api.term_command_done(
        Handler.context, term_id, exit_code, text, command, seconds, pending)
    server = ThreadingHTTPServer((HOST, settings.port), Handler)
    logger.info('editor on http://%s:%s, root %s, %d worktrees', HOST, settings.port, worktrees.root or '(first run: none yet)', len(worktrees.names))
    try:
        server.serve_forever()
    finally:
        terms.close_all()
