import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from editor import api, mcp, session
from editor.api import Context
from editor.plugins import PLUGINS_DIR, Plugins
from editor.session import Session
from editor.settings import Settings
from editor.worktrees import Worktrees


def call(ctx, method, params=None, id_=1):
    return mcp.handle(ctx, {'jsonrpc': '2.0', 'id': id_, 'method': method, 'params': params or {}})


def tool(ctx, name, **arguments):
    result = call(ctx, 'tools/call', {'name': name, 'arguments': arguments})['result']
    return result.get('isError', False), result['content'][0]['text']


class McpTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name).resolve()
        repo = root / 'main'
        repo.mkdir()
        subprocess.run(['git', 'init', '-q', str(repo)], check=True)
        (repo / 'a.py').write_text('one\ntwo\nthree\n')
        (root / 'secret.txt').write_text('outside')
        settings = Settings(root=root, max_depth=1, exclude=frozenset(), directories=(), port=8765, max_text_bytes=10000)
        self.ctx = Context(settings=settings, worktrees=Worktrees(root, 1, frozenset()), session=Session(), mcp_token='t')

    def tearDown(self):
        self.tmp.cleanup()

    def test_initialize_and_notifications(self):
        answer = call(self.ctx, 'initialize', {'protocolVersion': '2025-03-26'})
        instructions = answer['result']['instructions']
        self.assertIn('list_notes', instructions)
        self.assertIn('clear_notes', instructions)
        self.assertEqual(answer['result']['protocolVersion'], '2025-03-26')
        self.assertIsNone(mcp.handle(self.ctx, {'jsonrpc': '2.0', 'method': 'notifications/initialized'}))
        self.assertEqual(call(self.ctx, 'nope')['error']['code'], -32601)

    def test_no_tool_writes(self):
        names = {entry['name'] for entry in call(self.ctx, 'tools/list')['result']['tools']}
        self.assertIn('read_file', names)
        self.assertFalse(names & {'save_file', 'write_file', 'new_file', 'stage', 'commit'})
        self.assertEqual(call(self.ctx, 'tools/call', {'name': 'commit', 'arguments': {}})['error']['code'], -32602)

    def test_reads_through_the_api_checks(self):
        error, text = tool(self.ctx, 'read_file', worktree='main', path='a.py', from_line=2, to_line=3)
        self.assertFalse(error)
        self.assertEqual(text, '2| two\n3| three')
        error, text = tool(self.ctx, 'read_file', worktree='main', path='../secret.txt')
        self.assertTrue(error)
        self.assertIn('PathRefused', text)

    def test_view_unsaved_notes_and_tab_commands(self):
        error, text = tool(self.ctx, 'editor_view')
        self.assertTrue(error)
        selection = {'path': 'a.py', 'from_line': 2, 'to_line': 2, 'text': 'two'}
        view = {'worktree': 'main', 'tabs': ['file:a.py'], 'active': 'file:a.py', 'selection': selection}
        self.ctx.session.publish_view({**view, 'unsaved': {'a.py': 'one\nTWO\nthree\n'}})
        error, text = tool(self.ctx, 'editor_view')
        self.assertFalse(error)
        self.assertEqual(json.loads(text)['unsaved'], ['a.py'])
        error, text = tool(self.ctx, 'unsaved_changes')
        self.assertIn('-two\n+TWO', text)

        self.ctx.session.add_note({'worktree': 'main', 'path': 'a.py', 'from_line': 2, 'to_line': 2, 'quote': 'two', 'text': 'why?'})
        self.assertEqual(json.loads(tool(self.ctx, 'list_notes')[1])[0]['text'], 'why?')
        self.assertEqual(json.loads(tool(self.ctx, 'clear_notes')[1]), {'cleared': 1})

        self.assertFalse(tool(self.ctx, 'open_tab', path='a.py', kind='diff')[0])
        self.assertTrue(tool(self.ctx, 'open_tab', path='../secret.txt')[0])
        sent = [command for command in self.ctx.session.commands_after(0, wait_sec=0)['commands'] if command['action'] != 'notes']
        self.assertEqual(sent, [{'seq': 3, 'action': 'open', 'kind': 'diff', 'path': 'a.py', 'worktree': 'main'}])
        self.assertEqual(self.ctx.session.commands_after(-1)['commands'], [])
        self.assertEqual(self.ctx.session.commands_after(99, wait_sec=0)['last'], 3)


    def test_plugin_problems_and_status(self):
        self.assertEqual(json.loads(tool(self.ctx, 'plugin_status')[1]), {'plugins': [], 'log': []})
        plugins = Plugins(['python_syntax'], {}, 5, lambda file: None, folder=PLUGINS_DIR)
        ctx = Context(settings=self.ctx.settings, worktrees=self.ctx.worktrees, session=self.ctx.session, plugins=plugins)
        api.put_changed(ctx, {'w': 'main', 'path': 'a.py'}, {'text': 'def f(:\n'})
        plugins.wait_idle()
        everything = json.loads(tool(ctx, 'plugin_problems')[1])
        self.assertEqual([(entry['path'], entry['problems'][0]['plugin']) for entry in everything], [('a.py', 'python_syntax')])
        one = json.loads(tool(ctx, 'plugin_problems', worktree='main', path='a.py')[1])
        self.assertEqual(one[0]['problems'][0]['line'], 1)
        self.assertEqual(json.loads(tool(ctx, 'plugin_problems', worktree='other')[1]), [])
        self.assertEqual(json.loads(tool(ctx, 'plugin_status')[1])['plugins'][0]['status'], 'ok')

    def test_worktree_info(self):
        info = json.loads(tool(self.ctx, 'worktree_info', worktree='main')[1])
        self.assertEqual((info['worktree'], info['upstream'], info['pull_request'], info['commits']), ('main', None, None, []))
        self.assertIn('user', info)  # author/committer name+email, from the test process's git config
        self.assertEqual((info['kind'], info['main_worktree']), ('main', None))  # the fixture repo is its own main worktree

    def test_notes_on_the_worktree_edited_and_deleted_tell_the_ui(self):
        note_id = api.put_note(self.ctx, {}, {'worktree': 'main', 'path': '', 'from_line': None, 'to_line': None, 'quote': None, 'text': 'look'})['id']
        api.put_note_edit(self.ctx, {'id': str(note_id)}, {'text': 'look again'})
        notes = api.get_notes(self.ctx, {'w': 'main'})['notes']
        self.assertEqual([(note['on'], note['text']) for note in notes], [('worktree', 'look again')])
        on_info = api.put_note(self.ctx, {}, {'worktree': 'main', 'path': 'a.py', 'on': 'info', 'from_line': None, 'to_line': None, 'quote': 'Syntax compiles', 'text': 'why?'})['id']
        self.assertEqual(next(note['on'] for note in api.get_notes(self.ctx, {'w': 'main'})['notes'] if note['id'] == on_info), 'info')
        api.put_note_delete(self.ctx, {'id': str(on_info)})
        api.put_note_delete(self.ctx, {'id': str(note_id)})
        self.assertEqual(api.get_notes(self.ctx, {'w': 'main'})['notes'], [])
        actions = [command['action'] for command in self.ctx.session.commands_after(0, wait_sec=0)['commands']]
        self.assertEqual(actions, ['notes'] * 5)

    def test_add_note_and_reply_note_tools(self):
        error, text = tool(self.ctx, 'add_note', worktree='main', path='a.py', on='file', from_line=2, to_line=2, quote='two', text='why?')
        self.assertFalse(error)
        note_id = json.loads(text)['id']
        error, text = tool(self.ctx, 'reply_note', id=note_id, reply='because')
        self.assertFalse(error)
        notes = json.loads(tool(self.ctx, 'list_notes')[1])
        note = next(n for n in notes if n['id'] == note_id)
        self.assertEqual((note['text'], note['reply'], note['on'], note['from_line']), ('why?', 'because', 'file', 2))
        error, _ = tool(self.ctx, 'reply_note', id=note_id, reply='x' * (mcp.MAX_REPLY + 1))
        self.assertTrue(error)  # a reply is at most MAX_REPLY characters
        # A note on code lines has the shorter cap: its reply shows inside the code widget.
        error, _ = tool(self.ctx, 'reply_note', id=note_id, reply='x' * (session.MAX_REPLY_CODE + 1))
        self.assertTrue(error)
        error, _ = tool(self.ctx, 'reply_note', id=note_id, reply='x' * session.MAX_REPLY_CODE)
        self.assertFalse(error)
        # A note without lines keeps the full cap.
        error, text = tool(self.ctx, 'add_note', worktree='main', path='a.py', on='info', text='file-level?')
        file_note_id = json.loads(text)['id']
        error, _ = tool(self.ctx, 'reply_note', id=file_note_id, reply='y' * mcp.MAX_REPLY)
        self.assertFalse(error)
        error, _ = tool(self.ctx, 'reply_note', id=file_note_id, reply='y' * (mcp.MAX_REPLY + 1))
        self.assertTrue(error)
        tool(self.ctx, 'clear_notes')  # no ids: all
        error, _ = tool(self.ctx, 'add_note', worktree='nowhere', text='x')
        self.assertTrue(error)  # unknown worktree refused

if __name__ == '__main__':
    unittest.main()
