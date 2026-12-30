import unittest

from editor import runbook

MARKDOWN = """---
type: ops.runbook
title: Test the archival
---

Intro paragraph for the whole runbook.

Build it:
```sh
make build
```

Run the tests:
```sh
make test
```
"""


class RunbookTest(unittest.TestCase):
    def test_frontmatter_and_is_runbook(self):
        self.assertEqual(runbook.frontmatter(MARKDOWN), {'type': 'ops.runbook', 'title': 'Test the archival'})
        self.assertTrue(runbook.is_runbook(MARKDOWN))
        self.assertFalse(runbook.is_runbook('# just a doc\n'))
        self.assertFalse(runbook.is_runbook('---\ntype: other\n---\n'))
        self.assertIsNone(runbook.frontmatter('no frontmatter'))
        self.assertEqual(runbook.strip_frontmatter(MARKDOWN).strip()[:5], 'Intro')

    def test_parse_steps_are_the_code_blocks_with_the_paragraph_before(self):
        parsed = runbook.parse(MARKDOWN)
        self.assertEqual(parsed['title'], 'Test the archival')
        self.assertEqual(parsed['steps'], [
            {'text': 'Build it:', 'command': 'make build', 'variables': []},
            {'text': 'Run the tests:', 'command': 'make test', 'variables': []},
        ])
        self.assertEqual(parsed['vars'], {})

    def test_title_from_the_first_heading_when_not_in_frontmatter(self):
        parsed = runbook.parse('---\ntype: ops.runbook\n---\n\n# Deploy\n\nDo it:\n```sh\ndeploy.sh\n```\n')
        self.assertEqual(parsed['title'], 'Deploy')
        self.assertEqual(parsed['steps'], [{'text': 'Do it:', 'command': 'deploy.sh', 'variables': []}])

    def test_heading_right_before_the_block_is_the_brief(self):
        parsed = runbook.parse('---\ntype: ops.runbook\n---\n\n## 1. Build\n```sh\nmake\n```\n')
        self.assertEqual(parsed['steps'], [{'text': '1. Build', 'command': 'make', 'variables': []}])

    def test_step_without_preceding_paragraph_has_an_empty_brief(self):
        parsed = runbook.parse('---\ntype: ops.runbook\n---\n\n```sh\nls\n```\n')
        self.assertEqual(parsed['steps'], [{'text': '', 'command': 'ls', 'variables': []}])

    def test_serialize_round_trips_through_parse(self):
        steps = [{'text': 'build', 'command': 'make build'}, {'text': 'run'}]
        text = runbook.serialize('Test the archival', steps)
        self.assertTrue(runbook.is_runbook(text))
        parsed = runbook.parse(text)
        self.assertEqual(parsed['title'], 'Test the archival')
        self.assertEqual(parsed['steps'], [{'text': 'build', 'command': 'make build', 'variables': []}, {'text': 'run', 'command': '', 'variables': []}])

    def test_hard_limits(self):
        self.assertTrue(runbook.is_runbook('---\ntype: ops.runbook\n---\n\n```\nx\n```\n'))
        with self.assertRaises(ValueError):  # no command block at all
            runbook.parse('---\ntype: ops.runbook\n---\n\njust words\n')
        with self.assertRaises(ValueError):  # 51 blocks
            runbook.parse('---\ntype: ops.runbook\n---\n' + '\n\n```\nx\n```' * 51)
        with self.assertRaises(ValueError):  # one huge command
            runbook.parse('---\ntype: ops.runbook\n---\n\n```\n' + 'x' * (runbook.MAX_STEP_COMMAND + 1) + '\n```\n')
        with self.assertRaises(ValueError):  # the whole markdown over the cap
            runbook.parse('x' * (runbook.MAX_MARKDOWN + 1))

    def test_state_merge_and_keep(self):
        content = [{'text': 'a', 'command': 'ls'}, {'text': 'b', 'command': 'make test'}]
        state = runbook.state_of([{'text': 'a', 'command': 'ls', 'done': True, 'result': 'ok'}, {'text': 'b'}])
        self.assertEqual(state, [{'n': 1, 'done': True, 'result': 'ok'}, {'n': 2, 'done': False, 'result': None}])
        merged = runbook.merge_state(content, state)
        self.assertEqual(merged[0], {'text': 'a', 'command': 'ls', 'done': True, 'result': 'ok'})
        self.assertEqual(merged[1], {'text': 'b', 'command': 'make test', 'done': False, 'result': None})
        # after an edit: step 1's command unchanged keeps its state, a changed one starts fresh
        new_content = [{'text': 'a', 'command': 'ls'}, {'text': 'b2', 'command': 'make test2'}]
        kept = runbook.keep_state(merged, new_content)
        self.assertEqual(kept, [{'n': 1, 'done': True, 'result': 'ok'}, {'n': 2, 'done': False, 'result': None}])


VARS_MARKDOWN = """---
type: ops.runbook
title: Deploy
vars:
  profile: staging
  region:
---

Deploy to the region:
```sh
deploy --profile ${profile} --region ${region}
```

Show the home (shell var, untouched):
```sh
echo $HOME and ${HOME} and ${profile:-prod} and $${profile}
```
"""


class VarsTest(unittest.TestCase):
    def test_frontmatter_parses_the_vars_block(self):
        data = runbook.frontmatter(VARS_MARKDOWN)
        self.assertEqual(data['vars'], {'profile': 'staging', 'region': ''})
        self.assertEqual(runbook.frontmatter(MARKDOWN).get('vars'), None)  # no vars: key, no vars

    def test_parse_gives_vars_and_each_steps_variables(self):
        parsed = runbook.parse(VARS_MARKDOWN)
        self.assertEqual(parsed['vars'], {'profile': 'staging', 'region': None})  # empty default -> None
        self.assertEqual(parsed['steps'][0]['variables'], ['profile', 'region'])
        # $HOME, ${HOME}, ${profile:-prod} are not fill points; $${profile} is an escape
        self.assertEqual(parsed['steps'][1]['variables'], [])

    def test_fill_rules(self):
        values = {'profile': 'prod', 'region': 'eu-1'}
        text, missing = runbook.fill('deploy --profile ${profile} --region ${region}', values)
        self.assertEqual((text, missing), ('deploy --profile prod --region eu-1', []))
        # $name, ${HOME}, ${name:-…} untouched; $${name} -> literal ${name}
        text, missing = runbook.fill('echo $HOME ${HOME} ${profile:-dev} $${profile}', values)
        self.assertEqual((text, missing), ('echo $HOME ${HOME} ${profile:-dev} ${profile}', []))
        # a valueless declared variable: left as-is, listed missing; an undeclared name is not a fill point at all
        text, missing = runbook.fill('deploy ${region}', {'region': ''})
        self.assertEqual((text, missing), ('deploy ${region}', ['region']))
        text, missing = runbook.fill('deploy ${region}', {})
        self.assertEqual((text, missing), ('deploy ${region}', []))

    def test_variables_of(self):
        declared = {'profile': None, 'region': None}
        self.assertEqual(runbook.variables_of('a ${profile} b ${region} c ${profile}', declared), ['profile', 'region'])
        self.assertEqual(runbook.variables_of('$${profile} ${HOME} ${profile:-x} $profile', declared), [])

    def test_set_vars_rewrites_only_the_vars_block(self):
        out = runbook.set_vars(VARS_MARKDOWN, {'profile': 'prod', 'region': 'eu-1'})
        self.assertIn('vars:\n  profile: prod\n  region: eu-1', out)
        self.assertIn('title: Deploy', out)
        self.assertIn('deploy --profile ${profile} --region ${region}', out)  # the body untouched
        # and it parses back to the same steps with the new defaults
        parsed = runbook.parse(out)
        self.assertEqual(parsed['vars'], {'profile': 'prod', 'region': 'eu-1'})
        self.assertEqual([s['command'] for s in parsed['steps']], [s['command'] for s in runbook.parse(VARS_MARKDOWN)['steps']])
        # no vars block: one is added
        out2 = runbook.set_vars(MARKDOWN, {'x': '1'})
        self.assertIn('vars:\n  x: 1', out2)
        self.assertTrue(runbook.is_runbook(out2))

    def test_vars_caps(self):
        with self.assertRaises(ValueError):
            runbook.parse('---\ntype: ops.runbook\nvars:\n' + '\n'.join(f'  v{i}: x' for i in range(runbook.MAX_VARS + 1)) + '\n---\n\n```\nls\n```\n')
        with self.assertRaises(ValueError):
            runbook.parse('---\ntype: ops.runbook\nvars:\n  9bad: x\n---\n\n```\nls\n```\n')
        with self.assertRaises(ValueError):
            runbook.parse('---\ntype: ops.runbook\nvars:\n  ok: ' + 'x' * (runbook.MAX_VAR_VALUE + 1) + '\n---\n\n```\nls\n```\n')


class NoteVarsTest(unittest.TestCase):
    """The vars state on a runbook note: set_note_vars keeps it beside the note (not in the Markdown) unless save,
    and full_note returns vars, values and each step's raw + filled command."""

    def setUp(self):
        import tempfile
        from editor.db import Store
        from editor.session import Session
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(__import__('pathlib').Path(self.tmp.name) / 't.db')
        self.session = Session(self.store)
        self.note_id = self.session.add_note({'worktree': 'main', 'path': '', 'on': 'worktree', 'from_line': None,
                                               'to_line': None, 'quote': None, 'text': '',
                                               'markdown': VARS_MARKDOWN})

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_full_note_carries_vars_values_and_filled_steps(self):
        full = self.session.full_note(self.note_id)
        self.assertEqual(full['vars'], {'profile': 'staging', 'region': None})
        self.assertEqual(full['values'], {'profile': 'staging'})  # the frontmatter default is the effective value
        self.assertEqual(full['steps'][0]['filled'], 'deploy --profile staging --region ${region}')
        self.assertEqual(full['steps'][0]['missing'], ['region'])
        self.assertEqual(full['steps'][0]['command'], 'deploy --profile ${profile} --region ${region}')  # raw kept
        # set the values: filled follows, the Markdown is untouched
        full = self.session.set_note_vars(self.note_id, {'profile': 'prod', 'region': 'eu-1'})
        self.assertEqual(full['values'], {'profile': 'prod', 'region': 'eu-1'})
        self.assertEqual(full['steps'][0]['filled'], 'deploy --profile prod --region eu-1')
        self.assertEqual(full['steps'][0]['missing'], [])
        self.assertIn('${profile}', full['text'])  # the Markdown was not rewritten
        # an undeclared name is refused
        with self.assertRaises(ValueError):
            self.session.set_note_vars(self.note_id, {'nope': 'x'})
        with self.assertRaises(ValueError):
            self.session.set_note_vars(self.note_id, {'region': 'x' * (runbook.MAX_VAR_VALUE + 1)})

    def test_save_as_defaults_rewrites_only_the_vars_block(self):
        full = self.session.set_note_vars(self.note_id, {'profile': 'prod', 'region': 'eu-1'}, save=True)
        self.assertIn('vars:\n  profile: prod\n  region: eu-1', full['text'])
        self.assertIn('deploy --profile ${profile}', full['text'])
        self.assertEqual(self.session.full_note(self.note_id)['steps'][0]['filled'], 'deploy --profile prod --region eu-1')

    def test_api_route(self):
        from editor import api
        from editor.api import Context
        from editor.settings import Settings
        from editor.worktrees import Worktrees
        import pathlib
        root = pathlib.Path(self.tmp.name)
        ctx = Context(settings=Settings(root=root, max_depth=1, exclude=frozenset(), directories=(), port=8765,
                                        max_text_bytes=10000),
                      worktrees=Worktrees(root, 1, frozenset()), session=self.session, mcp_token='t')
        full = api.put_note_vars(ctx, {'id': str(self.note_id)}, {'values': {'region': 'us-2'}})
        self.assertEqual(full['values'], {'profile': 'staging', 'region': 'us-2'})  # stored over the default
        with self.assertRaises(ValueError):
            api.put_note_vars(ctx, {'id': str(self.note_id)}, {'values': 'not-an-object'})


if __name__ == '__main__':
    unittest.main()
