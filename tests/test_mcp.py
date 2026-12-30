import dataclasses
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
        self.assertIn('set_note_state', instructions)
        self.assertIn('context', instructions)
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

        note_id = self.ctx.session.add_note({'worktree': 'main', 'path': 'a.py', 'from_line': 2, 'to_line': 2, 'quote': 'two', 'text': 'why?'})
        # the list is summaries (preview, no full text); get_note returns the note in full
        summary = json.loads(tool(self.ctx, 'list_notes', types=['note', 'runbook'])[1])[0]
        self.assertEqual((summary['id'], summary['preview']), (note_id, 'why?'))
        self.assertNotIn('text', summary)
        self.assertEqual(json.loads(tool(self.ctx, 'get_note', id=note_id)[1])['text'], 'why?')
        self.assertEqual(json.loads(tool(self.ctx, 'clear_notes')[1]), {'cleared': 1})

        self.assertFalse(tool(self.ctx, 'open_tab', path='a.py', kind='diff')[0])
        self.assertTrue(tool(self.ctx, 'open_tab', path='../secret.txt')[0])
        sent = [command for command in self.ctx.session.commands_after(0, wait_sec=0)['commands'] if command['action'] != 'notes']
        self.assertEqual(sent, [{'seq': 3, 'action': 'open', 'kind': 'diff', 'path': 'a.py', 'worktree': 'main'}])
        self.assertEqual(self.ctx.session.commands_after(-1)['commands'], [])
        self.assertEqual(self.ctx.session.commands_after(99, wait_sec=0)['last'], 3)

    def test_refresh_tells_the_ui_to_reread(self):
        self.ctx.session.publish_view({'worktree': 'main', 'tabs': [], 'active': None, 'selection': None, 'unsaved': {}})
        error, text = tool(self.ctx, 'refresh')
        self.assertFalse(error)
        self.assertEqual(json.loads(text), {'sent': 1, 'worktree': 'main'})
        self.assertTrue(tool(self.ctx, 'refresh', worktree='nope')[0])
        sent = self.ctx.session.commands_after(0, wait_sec=0)['commands']
        self.assertEqual(sent, [{'seq': 1, 'action': 'refresh', 'worktree': 'main'}])

    def test_get_and_set_settings(self):
        from editor import settings as settings_module
        user = Path(self.tmp.name) / 'settings.user.toml'
        user.write_text(f'root = "{self.tmp.name}"\n')
        old = settings_module.USER_SETTINGS_FILE
        settings_module.USER_SETTINGS_FILE = user
        try:
            error, text = tool(self.ctx, 'get_settings')
            self.assertFalse(error)
            self.assertEqual(json.loads(text)['default_worktree'], '')
            error, text = tool(self.ctx, 'set_setting', key='default_worktree', value=str(Path(self.tmp.name) / 'main'))
            self.assertFalse(error)
            self.assertEqual(json.loads(text)['default_worktree'], 'main')  # an absolute path resolves to the name
            self.assertIn('default_worktree = "main"', user.read_text())
            error, text = tool(self.ctx, 'set_setting', key='harness_cwd', value='/tmp/parent', worktree='main')
            self.assertFalse(error)
            self.assertIn('[worktrees."main"]\nharness_cwd = "/tmp/parent"', user.read_text())
            error, text = tool(self.ctx, 'set_setting', key='harness_cwd_global', value=True, worktree='main')
            self.assertFalse(error)
            self.assertIn('harness_cwd_global = true', user.read_text())  # a real TOML boolean
            self.assertEqual(json.loads(text)['worktrees']['main'], {'harness_cwd': '/tmp/parent', 'harness_cwd_global': True})
            self.assertTrue(tool(self.ctx, 'set_setting', key='harness_cwd_global', value=True)[0])              # needs worktree
            self.assertTrue(tool(self.ctx, 'set_setting', key='harness_cwd_global', value='yes', worktree='main')[0])  # a boolean only
            self.assertTrue(tool(self.ctx, 'set_setting', key='harness_cwd_global', value=True, worktree='nowhere')[0])
            self.assertTrue(tool(self.ctx, 'set_setting', key='default_worktree', value='/nowhere')[0])  # no such worktree
            self.assertTrue(tool(self.ctx, 'set_setting', key='harness_cwd', value='/x')[0])             # needs worktree
            self.assertTrue(tool(self.ctx, 'set_setting', key='nope', value='x')[0])                    # not whitelisted
            error, text = tool(self.ctx, 'set_setting', key='agent_name', value='test agent')
            self.assertFalse(error)
            self.assertEqual(json.loads(text)['agent_name'], 'test agent')
            self.assertIn('agent_name = "test agent"', user.read_text())
            self.assertTrue(tool(self.ctx, 'set_setting', key='agent_name', value='x' * 51)[0])        # too long
            # live: the api sees it without a restart
            self.assertEqual(api.get_worktrees(self.ctx, {})['default'], 'main')
        finally:
            settings_module.USER_SETTINGS_FILE = old

    def test_checklist_notes(self):
        steps = [{'text': 'build', 'command': 'make build'}, {'text': 'run'}]
        error, text = tool(self.ctx, 'add_note', worktree='main', title='Test the archival', steps=steps)
        self.assertFalse(error)
        note_id = json.loads(text)['id']
        # the list shows the runbook as a summary: steps n/done only, no text/command/result
        group = next(n for n in json.loads(tool(self.ctx, 'list_notes', types=['note', 'runbook'])[1]) if n['id'] == note_id)
        self.assertEqual(group['title'], 'Test the archival')
        self.assertEqual(group['type'], 'runbook')
        self.assertEqual(group['steps'], [{'n': 1, 'done': False}, {'n': 2, 'done': False}])
        self.assertNotIn('text', group)
        full = json.loads(tool(self.ctx, 'get_note', id=note_id)[1])
        self.assertEqual([s['n'] for s in full['steps']], [1, 2])
        self.assertEqual(full['steps'][0]['command'], 'make build')
        self.assertFalse(full['steps'][0]['done'])

        error, text = tool(self.ctx, 'note_step', id=note_id, step=1, done=True, result='all green')
        self.assertFalse(error)
        group = next(n for n in json.loads(tool(self.ctx, 'list_notes', types=['note', 'runbook'])[1]) if n['id'] == note_id)
        self.assertEqual(group['steps'][0], {'n': 1, 'done': True})
        full = json.loads(tool(self.ctx, 'get_note', id=note_id)[1])
        self.assertTrue(full['steps'][0]['done'])
        self.assertEqual(full['steps'][0]['result'], 'all green')

        # a corrected plan replaces the whole group in one call
        error, text = tool(self.ctx, 'add_note', worktree='main', title='Test the archival v2', steps=[{'text': 'only step'}], replace=note_id)
        self.assertFalse(error)
        new_id = json.loads(text)['id']
        ids = [n['id'] for n in json.loads(tool(self.ctx, 'list_notes', types=['note', 'runbook'])[1])]
        self.assertNotIn(note_id, ids)
        self.assertIn(new_id, ids)

        # the hard rules: no steps on lines, at most 50 steps, a real step number
        self.assertTrue(tool(self.ctx, 'add_note', worktree='main', path='a.py', from_line=1, to_line=2, steps=[{'text': 's'}])[0])
        self.assertTrue(tool(self.ctx, 'add_note', worktree='main', title='x', steps=[{'text': 's'}] * 51)[0])
        self.assertTrue(tool(self.ctx, 'note_step', id=new_id, step=9)[0])

        # the type: steps make a runbook, a plain note is a note, runbook without steps and unknown types are refused
        error, text = tool(self.ctx, 'add_note', worktree='main', text='plain')
        plain = next(n for n in json.loads(tool(self.ctx, 'list_notes', types=['note', 'runbook'])[1]) if n['id'] == json.loads(text)['id'])
        self.assertEqual(plain['type'], 'note')
        self.assertTrue(tool(self.ctx, 'add_note', worktree='main', text='no steps', type='runbook')[0])
        self.assertTrue(tool(self.ctx, 'add_note', worktree='main', text='?', type='essay')[0])

    def test_runbook_as_a_markdown_entity(self):
        markdown = (
            '---\ntype: ops.runbook\ntitle: Ship it\n---\n\n'
            'Build first:\n```sh\nmake build\n```\n\nThen test:\n```sh\nmake test\n```\n'
        )
        error, text = tool(self.ctx, 'add_note', worktree='main', markdown=markdown)
        self.assertFalse(error)
        note_id = json.loads(text)['id']
        note = json.loads(tool(self.ctx, 'get_note', id=note_id)[1])
        self.assertEqual(note['type'], 'runbook')
        self.assertEqual(note['title'], 'Ship it')
        self.assertIn('type: ops.runbook', note['text'])  # the text is the Markdown entity
        self.assertEqual(note['steps'], [
            {'n': 1, 'text': 'Build first:', 'command': 'make build', 'done': False, 'result': None,
             'variables': [], 'filled': 'make build', 'missing': []},
            {'n': 2, 'text': 'Then test:', 'command': 'make test', 'done': False, 'result': None,
             'variables': [], 'filled': 'make test', 'missing': []},
        ])

        # note_step ticks a step of the Markdown runbook
        error, text = tool(self.ctx, 'note_step', id=note_id, step=2, done=True, result='green')
        self.assertFalse(error)
        note = json.loads(tool(self.ctx, 'get_note', id=note_id)[1])
        self.assertEqual(note['steps'][1]['done'], True)
        self.assertEqual(note['steps'][1]['result'], 'green')
        self.assertTrue(tool(self.ctx, 'note_step', id=note_id, step=3)[0])

        # the hard rules on the Markdown form: frontmatter required, no lines, markdown + steps refused together
        self.assertTrue(tool(self.ctx, 'add_note', worktree='main', markdown='# no frontmatter\n```\nx\n```\n')[0])
        self.assertTrue(tool(self.ctx, 'add_note', worktree='main', markdown=markdown, path='a.py', from_line=1, to_line=2)[0])
        self.assertTrue(tool(self.ctx, 'add_note', worktree='main', markdown=markdown, steps=[{'text': 's'}])[0])
        self.assertTrue(tool(self.ctx, 'add_note', worktree='main', markdown='---\ntype: ops.runbook\n---\n\nno blocks\n')[0])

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
        # the list endpoint returns summaries (preview, no full text); GET /api/note is the full one
        self.assertEqual([(note['on'], note['preview']) for note in notes], [('worktree', 'look again')])
        self.assertEqual(api.get_note(self.ctx, {'id': str(note_id)})['text'], 'look again')
        on_info = api.put_note(self.ctx, {}, {'worktree': 'main', 'path': 'a.py', 'on': 'info', 'from_line': None, 'to_line': None, 'quote': 'Syntax compiles', 'text': 'why?'})['id']
        self.assertEqual(next(note['on'] for note in api.get_notes(self.ctx, {'w': 'main'})['notes'] if note['id'] == on_info), 'info')
        self.assertEqual(api.get_notes(self.ctx, {'w': 'main', 'ids': str(on_info)})['notes'][0]['id'], on_info)  # the ids filter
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
        notes = json.loads(tool(self.ctx, 'list_notes', types=['note', 'runbook'])[1])
        note = next(n for n in notes if n['id'] == note_id)
        self.assertEqual((note['preview'], note['reply'], note['on'], note['from_line']), ('why?', 'because', 'file', 2))
        self.assertEqual(json.loads(tool(self.ctx, 'get_note', id=note_id)[1])['text'], 'why?')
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

    def test_context_notes(self):
        # a context is out of the queue: list_notes skips it by default
        error, text = tool(self.ctx, 'add_note', worktree='main', text='mid-refactor: notes feature', type='context')
        self.assertFalse(error)
        context_id = json.loads(text)['id']
        self.assertEqual(json.loads(tool(self.ctx, 'list_notes')[1]), [])  # the default lists the queue only
        contexts = json.loads(tool(self.ctx, 'list_notes', types=['context'])[1])
        self.assertEqual([(n['id'], n['type'], n['state']) for n in contexts], [(context_id, 'context', 'open')])
        self.assertIn('updated', contexts[0])
        # a plain note does show in the default listing
        tool(self.ctx, 'add_note', worktree='main', path='a.py', text='why?')
        self.assertEqual([n['type'] for n in json.loads(tool(self.ctx, 'list_notes')[1])], ['note'])
        # close it with set_note_state; clearing it is refused
        error, text = tool(self.ctx, 'set_note_state', id=context_id, state='done')
        self.assertFalse(error)
        self.assertEqual(json.loads(text)['state'], 'done')
        self.assertEqual(json.loads(tool(self.ctx, 'list_notes', types=['context'])[1])[0]['state'], 'done')
        error, text = tool(self.ctx, 'clear_notes', ids=[context_id])
        self.assertTrue(error)
        self.assertIn('not queue notes', text)
        self.assertTrue(tool(self.ctx, 'set_note_state', id=context_id, state='weird')[0])  # a real state only
        note_id = json.loads(tool(self.ctx, 'list_notes')[1])[0]['id']
        self.assertTrue(tool(self.ctx, 'set_note_state', id=note_id, state='done')[0])  # only a context has one
        # rewrite it in place via replace (by id — no worktree check, so a note on a gone worktree works too)
        error, text = tool(self.ctx, 'add_note', text='v2: shipping 0.10', type='context', replace=context_id)
        self.assertFalse(error)
        new_id = json.loads(text)['id']
        contexts = json.loads(tool(self.ctx, 'list_notes', types=['context'])[1])
        self.assertEqual([(n['id'], n['preview'], n['state']) for n in contexts], [(new_id, 'v2: shipping 0.10', 'open')])
        self.assertTrue(tool(self.ctx, 'add_note', text='x', replace=9999)[0])  # no such note to replace
        # delete_note removes any type by id, even on a worktree that no longer exists
        error, text = tool(self.ctx, 'add_note', worktree='main', text='orphan', type='context')
        orphan_id = json.loads(text)['id']
        gone = Path(self.tmp.name) / 'gone'
        gone.mkdir()  # a root with no checkouts: the worktree is gone
        self.ctx = dataclasses.replace(self.ctx, worktrees=Worktrees(gone, 1, frozenset()))
        error, text = tool(self.ctx, 'delete_note', id=orphan_id)
        self.assertFalse(error)
        self.assertEqual(json.loads(text), {'deleted': orphan_id})
        self.assertNotIn(orphan_id, [n['id'] for n in json.loads(tool(self.ctx, 'list_notes', types=['context'])[1])])
        # the queue sweep still clears only the plain notes
        self.assertEqual(json.loads(tool(self.ctx, 'clear_notes')[1]), {'cleared': 1})
        self.assertEqual(len(json.loads(tool(self.ctx, 'list_notes', types=['note', 'runbook', 'context'])[1])), 1)
        # the hard rules and an unknown type
        self.assertTrue(tool(self.ctx, 'list_notes', types=['essay'])[0])
        self.assertTrue(tool(self.ctx, 'add_note', worktree='main', path='a.py', from_line=1, to_line=1, text='c', type='context')[0])
        self.assertTrue(tool(self.ctx, 'add_note', worktree='main', text='', type='context')[0])
        self.assertTrue(tool(self.ctx, 'add_note', worktree='main', text='c', type='essay')[0])

if __name__ == '__main__':
    unittest.main()
