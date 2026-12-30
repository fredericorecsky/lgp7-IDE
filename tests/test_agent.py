import json
import os
import shlex
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from editor import agent, api, mcp
from editor.agent import run
from editor.api import Context
from editor.bus import Bus
from editor.db import Store
from editor.session import Session
from editor.settings import Settings
from editor.worktrees import Worktrees


def make_stub(root: Path, answer: str, name: str = 'fake-vibe') -> Path:
    """A fake harness CLI: records argv, env token, cwd and any --mcp-config file's content, then answers like
    `--output json` would."""
    stub = root / name
    stub.write_text(
        '#!/bin/sh\n'
        '{ echo ARGV; printf \'%s\\n\' "$@"; echo "TOKEN=$LGP7_MCP_TOKEN"; echo "VIBE_CLI=$VIBE_CLI"; echo "PWD=$PWD"; '
        'prev=""; for a in "$@"; do if [ "$prev" = "--mcp-config" ]; then echo MCPCONFIG; cat "$a"; fi; prev="$a"; done; } > "'
        + str(root / 'record.txt') + '"\n'
        'echo ' + shlex.quote(answer if isinstance(answer, str) else json.dumps(answer)) + '\n',
        encoding='utf-8',
    )
    stub.chmod(0o755)
    return stub


class AgentTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        repo = root / 'main'
        repo.mkdir()
        (repo / 'a.py').write_text('one\n')
        os.system(f'git -C {repo} init -q -b main && git -C {repo} add a.py '
                  f'&& git -C {repo} -c user.email=t@t -c user.name=t commit -qm init')
        self.root = root
        self.stub = make_stub(root, {'result': 'stub answer', 'session_id': 'sess-42', 'usage': {'total_tokens': 123, 'cost': 0.01}})
        settings = Settings(root=root, max_depth=1, exclude=frozenset(), directories=(), port=8765,
                            max_text_bytes=10000, agent_cli=str(self.stub))
        self.store = Store(root / 'test.db')
        self.ctx = Context(settings=settings, worktrees=Worktrees(root, 1, frozenset()),
                           session=Session(self.store), mcp_token='sekret-987')

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def record(self) -> str:
        return (self.root / 'record.txt').read_text(encoding='utf-8')

    def test_run_parses_json_stores_session_and_injects_context(self):
        answer = api.post_agent_run(self.ctx, {}, {'worktree': 'main', 'prompt': 'what is up'})
        self.assertTrue(answer['ok'])
        self.assertEqual((answer['answer'], answer['session_id'], answer['cli']), ('stub answer', 'sess-42', 'fake-vibe'))
        self.assertEqual(answer['usage']['total_tokens'], 123)
        self.assertEqual(answer['usage']['cost'], 0.01)
        self.assertAlmostEqual(answer['session_cost'], 0.01)  # the session's running total, kept in the db
        self.assertEqual(answer['permission'], 'edits')       # the default permission mode
        self.assertEqual(self.ctx.session.agent_session('main'), 'sess-42')  # kept for follow-ups
        record = self.record()
        self.assertIn('what is up', record)
        self.assertIn('accept-edits', record)           # the default mode: edits allowed, the rest allowlisted
        self.assertIn('--enabled-tools', record)
        self.assertNotIn('--auto-approve', record)      # only permission "all" auto-approves
        self.assertIn('branch: main', record)          # the editor's context preamble
        self.assertIn('TOKEN=sekret-987', record)              # the MCP token went via env, not the prompt
        self.assertNotIn('sekret-987', record.split('TOKEN=')[0])
        self.assertIn(f'PWD={self.root / "main"}', record)  # the run happened in the worktree

    def test_follow_up_resumes_the_stored_session(self):
        api.post_agent_run(self.ctx, {}, {'worktree': 'main', 'prompt': 'first'})
        self.assertIn('branch: main', self.record())  # a fresh run gets the context preamble
        api.post_agent_run(self.ctx, {}, {'worktree': 'main', 'prompt': 'second', 'resume': True})
        record = self.record()
        self.assertIn('--resume', record)
        self.assertIn('sess-42', record)
        self.assertIn('VIBE_CLI=python', record)  # the rust build rejects -p with --resume; the python CLI takes it
        self.assertIn('accept-edits', record)
        answer = run(self.ctx, {'worktree': 'main', 'prompt': 'second', 'resume': True})
        self.assertTrue(answer['resumed'])
        # a resumed session already has the context: the preamble is NOT resent, only a short marker
        self.assertNotIn('branch: main', record)
        self.assertIn('(follow-up in worktree main)', record)
        # a fresh run does not force the python CLI
        api.post_agent_run(self.ctx, {}, {'worktree': 'main', 'prompt': 'fresh'})
        self.assertIn('VIBE_CLI=\n', self.record() + '\n')
        self.assertIn('branch: main', self.record())

    def test_skill_prefixes_the_prompt(self):
        api.post_agent_run(self.ctx, {}, {'worktree': 'main', 'prompt': 'redo shot 03', 'skill': 'walkthrough-screenshots'})
        self.assertIn('/walkthrough-screenshots redo shot 03', self.record())

    def test_reset_forgets_the_session(self):
        api.post_agent_run(self.ctx, {}, {'worktree': 'main', 'prompt': 'first'})
        api.post_agent_reset(self.ctx, {}, {'worktree': 'main'})
        self.assertIsNone(self.ctx.session.agent_session('main'))
        api.post_agent_run(self.ctx, {}, {'worktree': 'main', 'prompt': 'again', 'resume': True})
        self.assertNotIn('--resume', self.record())

    def test_parse_takes_only_the_last_assistant_message_of_a_transcript(self):
        transcript = [
            {'sessionId': 's1', 'type': 'message', 'role': 'assistant',
             'content': [{'type': 'text', 'text': 'first answer'}]},
            {'type': 'message', 'role': 'user', 'content': [{'type': 'text', 'text': 'again'}]},
            {'type': 'message', 'role': 'assistant',
             'content': [{'type': 'text', 'text': 'second '}, {'type': 'text', 'text': 'answer'}]},
            {'usage': {'total_tokens': 9}},
        ]
        parsed = agent._parse(json.dumps(transcript))
        self.assertEqual(parsed['answer'], 'second \nanswer')  # not the whole transcript
        self.assertEqual(parsed['session_id'], 's1')
        self.assertEqual(parsed['usage'], {'total_tokens': 9})
        # an anthropic-style object: content is a list of role entries — last assistant entry only
        obj = {'content': [
            {'role': 'assistant', 'content': [{'type': 'text', 'text': 'old answer'}]},
            {'role': 'user', 'content': [{'type': 'text', 'text': 'more'}]},
            {'role': 'assistant', 'content': [{'type': 'text', 'text': 'new answer'}]},
        ], 'session_id': 's2'}
        self.assertEqual(agent._parse(json.dumps(obj))['answer'], 'new answer')
        # a plain result field wins as before
        self.assertEqual(agent._parse(json.dumps({'result': 'just this', 'session_id': 's3'}))['answer'], 'just this')

    def test_plain_stdout_is_the_answer(self):
        make_stub(self.root, 'just text, no json')
        answer = api.post_agent_run(self.ctx, {}, {'worktree': 'main', 'prompt': 'hi'})
        self.assertEqual(answer['answer'], 'just text, no json')
        self.assertIsNone(answer['session_id'])

    def test_endpoint_off_and_missing_cli(self):
        settings = Settings(root=self.root, max_depth=1, exclude=frozenset(), directories=(), port=8765,
                            max_text_bytes=10000, agent_cli=str(self.stub), agent_enabled=False)
        ctx = Context(settings=settings, worktrees=self.ctx.worktrees, session=self.ctx.session, mcp_token='sekret-987')
        self.assertFalse(api.post_agent_run(ctx, {}, {'worktree': 'main', 'prompt': 'hi'})['ok'])
        settings = Settings(root=self.root, max_depth=1, exclude=frozenset(), directories=(), port=8765,
                            max_text_bytes=10000, agent_cli='/nonexistent/agent-cli')
        ctx = Context(settings=settings, worktrees=self.ctx.worktrees, session=self.ctx.session, mcp_token='sekret-987')
        answer = api.post_agent_run(ctx, {}, {'worktree': 'main', 'prompt': 'hi'})
        self.assertFalse(answer['ok'])
        self.assertIn('could not start', answer['error'])

    def test_empty_prompt_refused(self):
        with self.assertRaises(ValueError):
            api.post_agent_run(self.ctx, {}, {'worktree': 'main', 'prompt': '  '})

    def test_one_run_per_worktree_at_a_time(self):
        lock = agent._lock_for('main')
        lock.acquire()
        try:
            answer = api.post_agent_run(self.ctx, {}, {'worktree': 'main', 'prompt': 'hi'})
            self.assertFalse(answer['ok'])
            self.assertIn('already in progress', answer['error'])
        finally:
            lock.release()
        answer = api.post_agent_run(self.ctx, {}, {'worktree': 'main', 'prompt': 'hi'})
        self.assertTrue(answer['ok'])  # the lock was released: the run goes through

    def test_agent_cli_setting_applies_now_and_is_written(self):
        from editor import settings as settings_module
        user = self.root / 'settings.user.toml'
        old_file = settings_module.USER_SETTINGS_FILE
        settings_module.USER_SETTINGS_FILE = user
        agent.set_agent_cli(None)
        try:
            answer = api.put_agent_settings(self.ctx, {}, {'agent_cli': str(self.stub)})
            self.assertEqual(answer['agent_cli'], str(self.stub))
            self.assertEqual(agent.agent_cli_value(self.ctx.settings), str(self.stub))  # in memory, no restart
            self.assertIn(f'agent_cli = "{self.stub}"', user.read_text(encoding='utf-8'))  # and persisted
            with self.assertRaises(ValueError):
                api.put_agent_settings(self.ctx, {}, {'agent_cli': '  '})
            with self.assertRaises(ValueError):
                api.put_agent_settings(self.ctx, {}, {'agent_cli': 'bad\nname'})
            # the agent's chat nickname travels the same route (live read, no restart needed for it)
            answer = api.put_agent_settings(self.ctx, {}, {'agent_name': 'test agent'})
            self.assertEqual(answer['agent_name'], 'test agent')
            self.assertIn('agent_name = "test agent"', user.read_text(encoding='utf-8'))
            self.assertEqual(api.get_agent_settings(self.ctx, {})['agent_name'], 'test agent')
            with self.assertRaises(ValueError):
                api.put_agent_settings(self.ctx, {}, {'agent_name': 'x' * 51})
            # the dropdown: 'auto' first, the known CLIs found on PATH, agent_cli_paths, and the current value
            current = api.get_agent_settings(self.ctx, {})
            self.assertEqual(current['agent_cli'], str(self.stub))
            self.assertEqual(current['choices'][0], 'auto')
            self.assertIn(str(self.stub), current['choices'])
            self.assertEqual(current['choices'], list(dict.fromkeys(current['choices'])))  # no duplicates
            self.ctx.settings.agent_cli_paths  # the setting exists (default: empty)
        finally:
            settings_module.USER_SETTINGS_FILE = old_file
            agent.set_agent_cli(None)
        # the setting from setUp is what runs when no override was set this run
        answer = api.post_agent_run(self.ctx, {}, {'worktree': 'main', 'prompt': 'hi'})
        self.assertTrue(answer['ok'])
        self.assertEqual(answer['cli'], 'fake-vibe')

    def test_agent_permission_setting_applies_now_and_is_written(self):
        from editor import settings as settings_module
        user = self.root / 'settings.user.toml'
        old_file = settings_module.USER_SETTINGS_FILE
        settings_module.USER_SETTINGS_FILE = user
        try:
            current = api.get_agent_settings(self.ctx, {})
            self.assertEqual(current['agent_permission'], 'edits')  # the default
            self.assertEqual(current['permissions'], ['edits', 'ask', 'all'])  # the dropdown's choices
            answer = api.put_agent_settings(self.ctx, {}, {'agent_permission': 'ask'})
            self.assertEqual(answer['agent_permission'], 'ask')
            self.assertEqual(agent.agent_permission_value(self.ctx.settings), 'ask')  # in memory, no restart
            self.assertIn('agent_permission = "ask"', user.read_text(encoding='utf-8'))  # and persisted
            with self.assertRaises(ValueError):
                api.put_agent_settings(self.ctx, {}, {'agent_permission': 'bogus'})
            api.post_agent_run(self.ctx, {}, {'worktree': 'main', 'prompt': 'hi'})
            self.assertIn('--agent\nask', self.record())  # the next run uses it (argv is one per line)
        finally:
            settings_module.USER_SETTINGS_FILE = old_file
            agent.set_agent_permission(None)

    def test_claude_argv_uses_claudes_own_flags(self):
        argv = agent._argv('/usr/bin/claude', self.root / 'main', 'prompt', 'sess-1', self.ctx.settings, permission='all')
        self.assertEqual(argv[:2], ['/usr/bin/claude', '-p'])
        self.assertIn('--output-format', argv)
        self.assertIn('json', argv)
        self.assertNotIn('--output', argv)          # vibe's flag: "unknown option '--output'" on claude
        self.assertNotIn('--cwd', argv)            # the process runs with cwd= already
        self.assertIn('--max-budget-usd', argv)
        self.assertIn(str(self.ctx.settings.agent_max_price), argv)
        self.assertNotIn('--max-turns', argv)      # claude has no such flag
        self.assertIn('--permission-mode', argv)    # auto-approve, claude's spelling
        self.assertIn('bypassPermissions', argv)
        self.assertIn('--resume', argv)
        self.assertIn('sess-1', argv)
        plain = agent._argv('claude', self.root / 'main', 'p', None, self.ctx.settings, permission='edits')
        self.assertIn('acceptEdits', plain)
        self.assertNotIn('bypassPermissions', plain)
        self.assertNotIn('--resume', plain)

    def test_default_worktree_resolves_and_harness_cwd_sets_the_run_directory(self):
        from editor import settings as settings_module
        user = self.root / 'settings.user.toml'
        old_file = settings_module.USER_SETTINGS_FILE
        settings_module.USER_SETTINGS_FILE = user
        try:
            # the consumers read the settings files live, so a change applies without a restart
            user.write_text(f'default_worktree = "{self.root / "main"}"\n\n[worktrees."main"]\nharness_cwd = "{self.root}"\n')
            answer = api.get_worktrees(self.ctx, {})
            self.assertEqual((answer['worktrees'], answer['default']), (['main'], 'main'))  # an absolute path resolves to the name
            answer = api.post_agent_run(self.ctx, {}, {'worktree': 'main', 'prompt': 'hi'})
            self.assertTrue(answer['ok'])
            record = self.record()
            self.assertIn(f'PWD={self.root}\n', record + '\n')            # the harness started in harness_cwd, not the worktree
            self.assertIn(f'\n{self.root}\n', record + '\n')                 # the --workdir argv got it too
            self.assertIn(f'harness cwd: {self.root}', record)                # and the fresh run's preamble says where
            user.write_text('[worktrees."main"]\nharness_cwd = "/nonexistent-xyz"\n')
            api.post_agent_run(self.ctx, {}, {'worktree': 'main', 'prompt': 'again'})
            self.assertIn(f'PWD={self.root / "main"}', self.record())       # a bogus harness_cwd falls back to the worktree
        finally:
            settings_module.USER_SETTINGS_FILE = old_file

    def test_harness_cwd_global_on_the_default_worktree_starts_every_run_there(self):
        from editor import settings as settings_module
        other = self.root / 'other'
        other.mkdir()
        os.system(f'git -C {other} init -q -b main')
        self.ctx.worktrees.refresh()  # the new checkout is known now
        user = self.root / 'settings.user.toml'
        old_file = settings_module.USER_SETTINGS_FILE
        settings_module.USER_SETTINGS_FILE = user
        try:
            user.write_text('default_worktree = "main"\n\n[worktrees."main"]\nharness_cwd = "%s"\nharness_cwd_global = true\n' % self.root)
            # a run for ANOTHER worktree starts in the default worktree's harness_cwd
            answer = api.post_agent_run(self.ctx, {}, {'worktree': 'other', 'prompt': 'hi'})
            self.assertTrue(answer['ok'])
            record = self.record()
            self.assertIn(f'PWD={self.root}\n', record + '\n')
            self.assertIn(f'harness cwd: {self.root}', record)
            # flag off: each worktree's own harness_cwd applies (here none — the worktree itself)
            user.write_text('default_worktree = "main"\n\n[worktrees."main"]\nharness_cwd = "%s"\nharness_cwd_global = false\n' % self.root)
            api.post_agent_run(self.ctx, {}, {'worktree': 'other', 'prompt': 'hi'})
            self.assertIn(f'PWD={other}', self.record())
            # flag on but a bogus harness_cwd: falls back to the worktree itself
            user.write_text('default_worktree = "main"\n\n[worktrees."main"]\nharness_cwd = "/nonexistent-xyz"\nharness_cwd_global = true\n')
            api.post_agent_run(self.ctx, {}, {'worktree': 'other', 'prompt': 'hi'})
            self.assertIn(f'PWD={other}', self.record())
        finally:
            settings_module.USER_SETTINGS_FILE = old_file


    def test_permission_modes_per_harness(self):
        s = self.ctx.settings
        vibe_all = agent._argv('vibe', self.root, 'p', None, s, permission='all')
        self.assertIn('--auto-approve', vibe_all)
        vibe_edits = agent._argv('vibe', self.root, 'p', None, s, permission='edits')
        self.assertIn('accept-edits', vibe_edits)
        self.assertIn('--enabled-tools', vibe_edits)
        self.assertIn('mcp__lgp7-ide__*', ' '.join(vibe_edits))
        self.assertNotIn('--auto-approve', vibe_edits)
        vibe_ask = agent._argv('vibe', self.root, 'p', None, s, permission='ask')
        self.assertIn('ask', vibe_ask)
        self.assertNotIn('--auto-approve', vibe_ask)
        claude_edits = agent._argv('claude', self.root, 'p', None, s, permission='edits')
        self.assertIn('acceptEdits', claude_edits)
        self.assertIn('--allowedTools', claude_edits)
        self.assertIn('mcp__lgp7-ide__*', ' '.join(claude_edits))
        claude_ask = agent._argv('claude', self.root, 'p', None, s, permission='ask')
        self.assertIn('--permission-prompt-tool', claude_ask)
        self.assertIn('mcp__lgp7-ide__approve', claude_ask)
        # the fixed preamble goes to claude as --append-system-prompt; the model as --model; vibe has neither flag
        modeled = Settings(root=self.root, max_depth=1, exclude=frozenset(), directories=(), port=8765,
                           max_text_bytes=10000, agent_cli='claude', agent_model='opus-x')
        argv = agent._argv('claude', self.root, 'p', None, modeled, permission='edits', system=agent.PREAMBLE_FIXED)
        self.assertIn('--append-system-prompt', argv)
        self.assertIn(agent.PREAMBLE_FIXED, argv)
        self.assertIn('--model', argv)
        self.assertIn('opus-x', argv)
        self.assertNotIn('--model', agent._argv('vibe', self.root, 'p', None, modeled, permission='edits'))
        # an unknown permission in settings falls back to edits at run level
        bogus = Settings(root=self.root, max_depth=1, exclude=frozenset(), directories=(), port=8765,
                         max_text_bytes=10000, agent_cli=str(self.stub), agent_permission='bogus')
        ctx = Context(settings=bogus, worktrees=self.ctx.worktrees, session=self.ctx.session, mcp_token='sekret-987')
        answer = api.post_agent_run(ctx, {}, {'worktree': 'main', 'prompt': 'hi'})
        self.assertEqual(answer['permission'], 'edits')

    def test_mcp_config_file_and_claude_run_uses_it(self):
        settings = self.ctx.settings
        on = agent._mcp_config_path(settings, True)
        text = on.read_text(encoding='utf-8')
        server = json.loads(text)['mcpServers']['lgp7-ide']
        self.assertEqual(server['url'], f'http://127.0.0.1:{settings.port}/mcp')
        self.assertEqual(server['headers']['Authorization'], 'Bearer ${LGP7_MCP_TOKEN}')
        self.assertNotIn('sekret-987', text)  # the token itself never lands in the file
        on.unlink()
        off = agent._mcp_config_path(settings, False)
        self.assertEqual(json.loads(off.read_text(encoding='utf-8')), {'mcpServers': {}})
        off.unlink()
        # a claude run passes the file with --strict-mcp-config, and the file is gone after the run
        stub = make_stub(self.root, {'result': 'ok', 'session_id': 's1'}, name='fake-claude')
        ctx = Context(settings=Settings(root=self.root, max_depth=1, exclude=frozenset(), directories=(), port=8765,
                                        max_text_bytes=10000, agent_cli=str(stub)),
                      worktrees=self.ctx.worktrees, session=self.ctx.session, mcp_token='sekret-987')
        # the toggle reads the settings files; pin it on so the test does not depend on the dev's own settings
        with mock.patch('editor.appearance.read', return_value={'agent_mcp': 'on'}):
            answer = api.post_agent_run(ctx, {}, {'worktree': 'main', 'prompt': 'hi'})
        self.assertTrue(answer['ok'])
        record = self.record()
        self.assertIn('--mcp-config', record)
        self.assertIn('--strict-mcp-config', record)
        self.assertIn('MCPCONFIG', record)
        self.assertIn('lgp7-ide', record)
        self.assertIn('Bearer ${LGP7_MCP_TOKEN}', record)
        lines = record.splitlines()
        config_path = lines[lines.index('--mcp-config') + 1]
        self.assertFalse(Path(config_path).exists())  # cleaned up after the run

    def test_agent_mcp_toggle_off_gives_claude_an_empty_server_list(self):
        stub = make_stub(self.root, {'result': 'ok', 'session_id': 's1'}, name='fake-claude')
        ctx = Context(settings=Settings(root=self.root, max_depth=1, exclude=frozenset(), directories=(), port=8765,
                                        max_text_bytes=10000, agent_cli=str(stub)),
                      worktrees=self.ctx.worktrees, session=self.ctx.session, mcp_token='sekret-987')
        with mock.patch('editor.appearance.read', return_value={'agent_mcp': 'off'}):
            answer = api.post_agent_run(ctx, {}, {'worktree': 'main', 'prompt': 'hi'})
        self.assertTrue(answer['ok'])
        record = self.record()
        self.assertIn('MCPCONFIG', record)
        self.assertIn('{"mcpServers": {}}', record)
        self.assertNotIn('lgp7-ide', record.split('MCPCONFIG')[1])

    def test_approve_flow_parks_posts_and_resolves(self):
        bus = Bus()
        _, q = bus.subscribe()
        ctx = Context(settings=self.ctx.settings, worktrees=self.ctx.worktrees, session=self.ctx.session,
                      mcp_token='sekret-987', bus=bus)
        parked = {}
        thread = threading.Thread(target=lambda: parked.setdefault('allow', agent.request_approval(ctx, 'Bash', {'command': 'make test'})))
        thread.start()
        event = q.get(timeout=5)
        self.assertEqual((event['kind'], event['action'], event['tool']), ('command', 'agent_approve', 'Bash'))
        self.assertIn('make test', event['input'])
        self.assertTrue(api.put_agent_approve(ctx, {}, {'id': event['id'], 'allow': True})['ok'])
        thread.join(timeout=5)
        self.assertTrue(parked['allow'])
        with self.assertRaises(ValueError):  # already answered: nothing is waiting anymore
            api.put_agent_approve(ctx, {}, {'id': event['id'], 'allow': False})
        # a deny answer
        thread = threading.Thread(target=lambda: parked.setdefault('deny', agent.request_approval(ctx, 'Write', {})))
        thread.start()
        event = q.get(timeout=5)
        api.put_agent_approve(ctx, {}, {'id': event['id'], 'allow': False})
        thread.join(timeout=5)
        self.assertFalse(parked['deny'])
        # no page answering: the timeout denies (its own command goes to the bus — drain it)
        with mock.patch.object(agent, 'APPROVE_TIMEOUT_SEC', 0.05):
            self.assertFalse(agent.request_approval(ctx, 'Bash', {}))
        q.get(timeout=5)
        # the MCP tool itself: listed, and a tools/call parks until the page answers, in claude's shape
        names = {entry['name'] for entry in mcp.handle(ctx, {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/list'})['result']['tools']}
        self.assertIn('approve', names)
        answer = {}
        thread = threading.Thread(target=lambda: answer.setdefault('r', mcp.handle(ctx, {
            'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call',
            'params': {'name': 'approve', 'arguments': {'tool_name': 'Write', 'input': {'path': 'x'}}}})))
        thread.start()
        event = q.get(timeout=5)
        api.put_agent_approve(ctx, {}, {'id': event['id'], 'allow': True})
        thread.join(timeout=5)
        text = answer['r']['result']['content'][0]['text']
        self.assertIn('"behavior": "allow"', text)
        self.assertIn('updatedInput', text)

    def test_parse_normalizes_usage_across_shapes(self):
        claude = {'result': 'done', 'session_id': 's', 'total_cost_usd': 0.04, 'num_turns': 3, 'duration_ms': 5200,
                  'usage': {'input_tokens': 1000, 'output_tokens': 200, 'cache_read_input_tokens': 8000,
                            'cache_creation_input_tokens': 500}}
        usage = agent._parse(json.dumps(claude))['usage']
        self.assertEqual(usage['cost'], 0.04)
        self.assertEqual(usage['num_turns'], 3)
        self.assertEqual(usage['duration_ms'], 5200)
        self.assertEqual(usage['cache_read'], 8000)
        self.assertEqual(usage['cache_pct'], round(100 * 8000 / 9000))
        self.assertEqual(usage['total_tokens'], 1000 + 200 + 8000 + 500)
        transcript = [{'sessionId': 'v1', 'type': 'message', 'role': 'assistant', 'content': [{'type': 'text', 'text': 'hi'}]},
                      {'usage': {'input_tokens': 10, 'output_tokens': 5, 'cache_read_input_tokens': 90},
                       'total_cost_usd': 0.001, 'num_turns': 2}]
        parsed = agent._parse(json.dumps(transcript))
        self.assertEqual((parsed['answer'], parsed['session_id']), ('hi', 'v1'))
        self.assertEqual(parsed['usage']['cost'], 0.001)
        self.assertEqual(parsed['usage']['num_turns'], 2)
        self.assertEqual(parsed['usage']['cache_pct'], 90)
        self.assertEqual(parsed['usage']['total_tokens'], 105)

    def test_session_cost_accumulates_per_session_and_resets_with_it(self):
        first = api.post_agent_run(self.ctx, {}, {'worktree': 'main', 'prompt': 'one'})
        self.assertAlmostEqual(first['session_cost'], 0.01)
        second = api.post_agent_run(self.ctx, {}, {'worktree': 'main', 'prompt': 'two'})
        self.assertAlmostEqual(second['session_cost'], 0.02)  # same session id: the total adds up
        self.assertAlmostEqual(self.ctx.session.agent_session_cost('main'), 0.02)
        api.post_agent_reset(self.ctx, {}, {'worktree': 'main'})
        self.assertEqual(self.ctx.session.agent_session_cost('main'), 0.0)

    def test_timeout_kills_the_whole_process_group(self):
        stub = self.root / 'fake-vibe'
        stub.write_text('#!/bin/sh\necho $$ > "' + str(self.root / 'pid.txt') + '"\nsleep 30\n')
        stub.chmod(0o755)
        settings = Settings(root=self.root, max_depth=1, exclude=frozenset(), directories=(), port=8765,
                            max_text_bytes=10000, agent_cli=str(stub), agent_timeout_sec=0.3)
        ctx = Context(settings=settings, worktrees=self.ctx.worktrees, session=self.ctx.session, mcp_token='t')
        answer = api.post_agent_run(ctx, {}, {'worktree': 'main', 'prompt': 'hi'})
        self.assertFalse(answer['ok'])
        self.assertIn('timed out', answer['error'])
        pid = int((self.root / 'pid.txt').read_text().strip())
        for _ in range(50):
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return  # the run's process group is dead
            time.sleep(0.05)
        self.fail('the timed-out run is still alive')


if __name__ == '__main__':
    unittest.main()
