import unittest
from email.message import Message
from pathlib import Path

from editor.api import Context
from editor.server import Handler
from editor.settings import Settings


def refusal(method='GET', path='/api/tree', **headers):
    handler = Handler.__new__(Handler)
    settings = Settings(root=Path('/tmp'), max_depth=1, exclude=frozenset(), directories=(), port=8765, max_text_bytes=100)
    handler.context = Context(settings=settings, worktrees=None, mcp_token='secret')
    handler.headers = Message()
    for name, value in {'Host': '127.0.0.1:8765', 'X-Editor': '1', **headers}.items():
        if value is not None:
            handler.headers[name] = value
    return handler._refusal(method, path)


class RequestChecksTest(unittest.TestCase):
    def test_accepts_our_own_requests(self):
        self.assertIsNone(refusal())
        self.assertIsNone(refusal(Host='localhost:8765', Origin='http://localhost:8765', **{'Sec-Fetch-Site': 'same-origin'}))
        self.assertIsNone(refusal(path='/raw', **{'X-Editor': None}))

    def test_refuses_another_host_origin_or_site(self):
        self.assertEqual(refusal(Host='evil.example:8765'), 'unexpected host')
        self.assertEqual(refusal(Origin='http://evil.example'), 'unexpected origin')
        self.assertEqual(refusal(**{'Sec-Fetch-Site': 'cross-site'}), 'cross-site request')

    def test_a_sandboxed_preview_frame_may_load_raw_images(self):
        # an opaque-origin frame sends no (or a null) Origin and Sec-Fetch-Site: cross-site
        self.assertIsNone(refusal(path='/raw', **{'Sec-Fetch-Site': 'cross-site', 'X-Editor': None}))
        self.assertIsNone(refusal(path='/raw', Origin='null', **{'Sec-Fetch-Site': 'cross-site', 'X-Editor': None}))
        self.assertEqual(refusal(path='/api/file', Origin='null', **{'Sec-Fetch-Site': 'cross-site'}), 'cross-site request')
        self.assertEqual(refusal(method='PUT', path='/raw', **{'Sec-Fetch-Site': 'cross-site'}), 'cross-site request')

    def test_api_calls_and_writes_need_the_header(self):
        self.assertEqual(refusal(**{'X-Editor': None}), 'missing X-Editor header')
        self.assertEqual(refusal(method='PUT', path='/api/file', **{'X-Editor': None}), 'missing X-Editor header')

    def test_mcp_needs_the_token_and_refuses_browsers(self):
        mcp = {'method': 'POST', 'path': '/mcp', 'X-Editor': None}
        self.assertIsNone(refusal(**mcp, Authorization='Bearer secret'))
        self.assertEqual(refusal(**mcp), 'missing or wrong MCP token')
        self.assertEqual(refusal(**mcp, Authorization='Bearer wrong'), 'missing or wrong MCP token')
        self.assertEqual(refusal(**mcp, Authorization='Bearer secret', Origin='http://127.0.0.1:8765'), 'browsers may not call /mcp')
        self.assertEqual(refusal(**mcp, Authorization='Bearer secret', Host='evil.example:8765'), 'unexpected host')


if __name__ == '__main__':
    unittest.main()
