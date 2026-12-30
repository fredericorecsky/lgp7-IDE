"""The lifecycle commands (editor/control.py): start/stop/status/toggle against a temporary editor folder and a
free port. The temp folder holds a stub `editor` package that serves one HTTP answer on the test port, so the
spawned server is real but needs nothing. LGP7_NO_OPEN=1 keeps every command from opening a window.
"""

import json
import os
import socket
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

from editor import control

STUB = '''import os
from http.server import BaseHTTPRequestHandler, HTTPServer


class H(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b'ok')

    def log_message(self, *args):
        pass


HTTPServer(('127.0.0.1', int(os.environ['LGP7_TEST_PORT'])), H).serve_forever()
'''


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 0))
        return probe.getsockname()[1]


class ControlTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        (self.root / 'editor').mkdir()
        (self.root / 'editor' / '__init__.py').write_text('')
        (self.root / 'editor' / '__main__.py').write_text(STUB)
        self.port = free_port()
        self._saved = (control.EDITOR_DIR, control.PID_FILE, control.LOG_FILE, control.load_settings)
        control.EDITOR_DIR = self.root
        control.PID_FILE = self.root / '.editor.pid'
        control.LOG_FILE = self.root / 'editor.log'
        control.load_settings = lambda: SimpleNamespace(port=self.port)
        os.environ['LGP7_NO_OPEN'] = '1'
        os.environ['LGP7_TEST_PORT'] = str(self.port)
        self.addCleanup(self._restore)

    def _restore(self):
        control.EDITOR_DIR, control.PID_FILE, control.LOG_FILE, control.load_settings = self._saved
        os.environ.pop('LGP7_NO_OPEN', None)
        os.environ.pop('LGP7_TEST_PORT', None)
        self.tmp.cleanup()

    def wait_stopped(self, pid, timeout=5):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                os.kill(pid, 0)
            except OSError:
                return
            time.sleep(0.05)
        self.fail(f'pid {pid} still alive')

    def test_start_status_stop_toggle(self):
        self.assertEqual(control.start(no_open=True), 0)
        record = json.loads(control.PID_FILE.read_text())
        self.assertEqual(record['port'], self.port)
        self.assertTrue(control._is_editor_process(record['pid']))
        self.assertEqual(control.status(), 0)
        # toggle on an up-to-date editor stops it
        self.assertEqual(control.toggle(), 0)
        self.assertFalse(control.PID_FILE.exists())
        self.wait_stopped(record['pid'])
        self.assertEqual(control.status(), 3)
        # toggle when not running starts it
        self.assertEqual(control.toggle(), 0)
        self.assertTrue(control.PID_FILE.exists())
        new_pid = json.loads(control.PID_FILE.read_text())['pid']
        self.assertNotEqual(new_pid, record['pid'])
        self.assertEqual(control.stop(), 0)
        self.wait_stopped(new_pid)

    def test_stop_when_not_running_exits_0(self):
        self.assertEqual(control.stop(), 0)

    def test_stale_pid_of_finished_process_is_replaced(self):
        dead = subprocess.Popen(['sleep', '0.05'])
        dead.wait()  # a pid that no longer exists
        control.PID_FILE.write_text(str(dead.pid))
        self.assertIsNone(control._running())  # stale: removed
        self.assertFalse(control.PID_FILE.exists())
        self.assertEqual(control.start(no_open=True), 0)
        control.stop()

    def test_pid_of_unrelated_live_process_is_stale(self):
        sleeper = subprocess.Popen(['sleep', '30'])
        self.addCleanup(sleeper.kill)
        control.PID_FILE.write_text(str(sleeper.pid))
        self.assertIsNone(control._running())  # alive, but not this editor
        self.assertEqual(control.start(no_open=True), 0)
        control.stop()
        sleeper.kill()

    def test_taken_port_fails_with_the_port_in_the_message(self):
        import io
        import contextlib
        with socket.socket() as blocker:
            blocker.bind(('127.0.0.1', self.port))
            blocker.listen(1)
            stderr = io.StringIO()
            with contextlib.redirect_stderr(stderr):
                code = control.start(no_open=True)
            self.assertEqual(code, 1)
            self.assertIn(str(self.port), stderr.getvalue())

    def test_code_change_is_reported_and_toggle_restarts(self):
        subprocess.run(['git', 'init', '-q', str(self.root)], check=True)
        subprocess.run(['git', '-C', str(self.root), 'add', '-A'], check=True)
        subprocess.run(['git', '-C', str(self.root), '-c', 'user.email=t@t', '-c', 'user.name=t', 'commit', '-qm', 'one'], check=True)
        self.assertEqual(control.start(no_open=True), 0)
        first = json.loads(control.PID_FILE.read_text())
        subprocess.run(['git', '-C', str(self.root), '-c', 'user.email=t@t', '-c', 'user.name=t', 'commit', '-q', '--allow-empty', '-m', 'two'], check=True)
        self.assertIsNotNone(control._mismatch(first))  # commit on disk differs
        self.assertEqual(control.toggle(), 0)  # restarts instead of stopping
        second = json.loads(control.PID_FILE.read_text())
        self.assertNotEqual(first['pid'], second['pid'])
        self.assertEqual(second['commit'][:7], subprocess.run(['git', '-C', str(self.root), 'rev-parse', 'HEAD'], capture_output=True, text=True).stdout.strip()[:7])
        control.stop()

    def test_legacy_plain_number_pid_file_is_read(self):
        self.assertEqual(control.start(no_open=True), 0)
        pid = json.loads(control.PID_FILE.read_text())['pid']
        control.PID_FILE.write_text(str(pid))  # the old make-era format
        self.assertEqual(control._running()['pid'], pid)
        self.assertEqual(control.status(), 0)
        control.stop()

    def test_logs_prints_the_log(self):
        control.LOG_FILE.write_text('line one\nline two\n')
        self.assertEqual(control.logs(follow=False), 0)


if __name__ == '__main__':
    unittest.main()
