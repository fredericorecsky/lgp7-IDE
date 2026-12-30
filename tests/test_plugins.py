import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

from editor import api, plugin_api
from editor.api import Context
from editor.plugin_api import FileInfo
from editor.plugins import PLUGINS_DIR, Plugins
from editor.session import Session
from editor.settings import Settings
from editor.worktrees import Worktrees

PLUGINS = {
    'refuse_todo': '''
        from editor.plugin_api import Problem, Verdict
        LANGUAGES = {'python'}
        def before_save(file, text, api):
            if 'TODO' in text:
                return Verdict(problems=[Problem(line=1, message='no TODO')])
    ''',
    'upper': '''
        from editor.plugin_api import Verdict
        def before_save(file, text, api):
            return Verdict(text=text.upper())
    ''',
    'missing_tool': '''
        def check(api):
            return None if api.which('/nonexistent/tool') else 'tool not found at /nonexistent/tool'
        def before_save(file, text, api):
            raise AssertionError('never called')
    ''',
    'broken': '''
        def before_save(file, text, api):
            raise RuntimeError('bug')
    ''',
    'slow': '''
        import time
        def before_save(file, text, api):
            time.sleep(1)
    ''',
    'saved_log': '''
        from editor.plugin_api import Problem
        def on_file_saved(event, api):
            api.report(event.file, [Problem(line=2, message='seen', severity='warning', column=api.settings['column'])])
    ''',
}


def info(path='a.py', language='python'):
    return FileInfo('main', path, Path('/tmp') / path, language, False)


class PluginsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        for name, source in PLUGINS.items():
            (self.folder / f'{name}.py').write_text(textwrap.dedent(source))
        self.changes = []

    def tearDown(self):
        self.tmp.cleanup()

    def plugins(self, *names, settings=None, timeout=5):
        # user_folder points into the tmp dir (empty unless the test fills it), so the real plugins_user/ never leaks in
        return Plugins(names, settings or {}, timeout, self.changes.append, folder=self.folder, user_folder=self.folder / 'plugins_user')

    def test_a_hook_refuses_only_its_languages(self):
        plugins = self.plugins('refuse_todo')
        text, problems = plugins.before_save(info(), '# TODO\n')
        self.assertEqual([(p['plugin'], p['severity'], p['message']) for p in problems], [('refuse_todo', 'error', 'no TODO')])
        self.assertEqual(plugins.problems('main', 'a.py')[0]['line'], 1)
        self.assertEqual(plugins.before_save(info('a.md', 'markdown'), '# TODO\n'), ('# TODO\n', []))
        plugins.before_save(info(), 'done\n')
        self.assertEqual(plugins.problems('main', 'a.py'), [])

    def test_a_formatter_replaces_the_text_unless_the_save_is_refused(self):
        self.assertEqual(self.plugins('upper').before_save(info(), 'x = 1\n')[0], 'X = 1\n')
        self.assertEqual(self.plugins('refuse_todo', 'upper').before_save(info(), 'todo TODO')[0], 'todo TODO')

    def test_unavailable_failing_and_slow_plugins_never_stop_a_save(self):
        plugins = self.plugins('missing_tool', 'broken', 'slow', 'nope', timeout=0.2)
        self.assertEqual(plugins.before_save(info(), 'x\n'), ('x\n', []))
        statuses = {s['name']: (s['status'], s['message']) for s in plugins.statuses()}
        self.assertEqual(statuses['missing_tool'], ('unavailable', 'tool not found at /nonexistent/tool'))
        self.assertEqual(statuses['broken'][0], 'failing')
        self.assertIn('RuntimeError', statuses['broken'][1])
        self.assertEqual(statuses['slow'], ('failing', 'before_save took over 0.2 s'))
        self.assertEqual(statuses['nope'][0], 'unavailable')
        self.assertIn('nope.py', statuses['nope'][1])
        self.assertIn(None, self.changes)
        log = [(line['plugin'], line['message']) for line in plugins.log()]
        self.assertIn(('missing_tool', 'unavailable: tool not found at /nonexistent/tool'), log)
        self.assertTrue(any(name == 'broken' and message.startswith('loaded from ') and message.endswith('broken.py') for name, message in log))
        self.assertTrue(any(name == 'slow' and message.startswith('failing') for name, message in log))

    def test_on_handled_follows_every_event_even_without_handlers(self):
        handled = []
        plugins = Plugins(['refuse_todo'], {}, 5, self.changes.append, folder=self.folder, on_handled=handled.append)
        plugins.emit('file.changed', info(), text='x')
        plugins.wait_idle()
        self.assertEqual([(event.name, event.data) for event in handled], [('file.changed', {'text': 'x'})])

    def test_events_reach_their_handlers_and_reports_are_kept_per_plugin(self):
        plugins = self.plugins('saved_log', settings={'saved_log': {'column': 3}})
        plugins.emit('file.read', info())
        plugins.emit('file.saved', info())
        plugins.wait_idle()
        self.assertEqual(plugins.problems('main', 'a.py'), [
            {'plugin': 'saved_log', 'line': 2, 'message': 'seen', 'column': 3, 'end_line': None, 'end_column': None, 'severity': 'warning'},
        ])
        self.assertIn(info(), self.changes)


class PythonSyntaxPluginTest(unittest.TestCase):
    def test_refuses_code_that_does_not_compile(self):
        plugins = Plugins(['python_syntax'], {}, 5, lambda file: None, folder=PLUGINS_DIR)
        self.assertEqual(plugins.before_save(info(), 'x = (1,\n'), ('x = (1,\n', plugins.problems('main', 'a.py')))
        problem = plugins.problems('main', 'a.py')[0]
        self.assertEqual((problem['line'], problem['severity']), (1, 'error'))
        self.assertEqual(plugins.before_save(info(), 'x = 1\n'), ('x = 1\n', []))

    def test_underlines_unsaved_text_after_a_pause(self):
        plugins = Plugins(['python_syntax'], {}, 5, lambda file: None, folder=PLUGINS_DIR)
        plugins.emit('file.changed', info(), text='def f(:\n')
        plugins.wait_idle()
        self.assertEqual([(p['line'], p['severity']) for p in plugins.problems('main', 'a.py')], [(1, 'error')])
        plugins.emit('file.changed', info(), text='def f():\n    pass\n')
        plugins.wait_idle()
        self.assertEqual(plugins.problems('main', 'a.py'), [])



FAKE_GH = """#!/bin/sh
case "$1 $2" in
  "auth status") exit 0 ;;
  "pr view") [ -f no_pr ] && { echo 'no pull requests found' >&2; exit 1; }
    echo '{"number": 7, "title": "Add x", "state": "OPEN", "url": "https://example.invalid/pr/7", "isDraft": true,'
    echo ' "baseRefName": "main", "headRefName": "feature", "reviewDecision": "REVIEW_REQUIRED",'
    echo ' "statusCheckRollup": [{"conclusion": "SUCCESS"}, {"conclusion": "FAILURE"}, {"status": "IN_PROGRESS"}]}' ;;
esac
"""


class GithubPluginTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        gh = self.folder / 'gh'
        gh.write_text(FAKE_GH)
        gh.chmod(0o755)
        self.changed = []
        self.plugins = Plugins(['github'], {'github': {'binary': str(gh), 'refresh_sec': 0}}, 5, lambda file: None,
                               folder=PLUGINS_DIR, on_worktree_change=self.changed.append)

    def tearDown(self):
        self.tmp.cleanup()

    def status(self):
        self.plugins.emit('git.status', worktree='main', folder=self.folder, branch='feature')
        self.plugins.wait_idle()

    def test_reports_the_pull_request_of_the_branch_then_none(self):
        self.assertEqual(self.plugins.statuses()[0]['status'], 'ok')
        self.status()
        self.assertEqual(self.plugins.pull_request('main'), {
            'source': 'github', 'number': 7, 'title': 'Add x', 'state': 'open', 'url': 'https://example.invalid/pr/7',
            'draft': True, 'base': 'main', 'head': 'feature', 'review': 'review required',
            'checks': '1 passed, 1 failed, 1 pending',
        })
        (self.folder / 'no_pr').write_text('')
        self.status()
        self.assertIsNone(self.plugins.pull_request('main'))
        self.assertEqual(self.changed, ['main', 'main'])

    def test_unavailable_without_gh(self):
        plugins = Plugins(['github'], {'github': {'binary': '/nonexistent/gh'}}, 5, lambda file: None, folder=PLUGINS_DIR)
        self.assertEqual(plugins.statuses()[0]['status'], 'unavailable')

class SaveThroughTheApiTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name).resolve()
        self.repo = root / 'main'
        self.repo.mkdir()
        subprocess.run(['git', 'init', '-q', str(self.repo)], check=True)
        (self.repo / 'a.py').write_text('x = 1\n')
        settings = Settings(root=root, max_depth=1, exclude=frozenset(), directories=(), port=8765, max_text_bytes=10000)
        plugins = Plugins(['python_syntax'], {}, 5, lambda file: None, folder=PLUGINS_DIR)
        self.ctx = Context(settings=settings, worktrees=Worktrees(root, 1, frozenset()), session=Session(), plugins=plugins)

    def tearDown(self):
        self.tmp.cleanup()

    def test_a_refused_save_writes_nothing_and_answers_the_problems(self):
        params = {'w': 'main', 'path': 'a.py'}
        file = api.get_file(self.ctx, params)
        self.assertEqual(file['language'], 'python')
        with self.assertRaises(api.SaveRefused) as refused:
            api.put_file(self.ctx, params, {'text': 'x = (\n', 'version': file['version']})
        self.assertEqual(refused.exception.details['problems'][0]['plugin'], 'python_syntax')
        self.assertEqual((self.repo / 'a.py').read_text(), 'x = 1\n')
        self.assertEqual(len(api.get_problems(self.ctx, params)['problems']), 1)
        api.put_changed(self.ctx, params, {'text': 'x = 2\n'})
        self.ctx.plugins.wait_idle()
        self.assertEqual(api.get_problems(self.ctx, params)['problems'], [])
        self.assertEqual((self.repo / 'a.py').read_text(), 'x = 1\n')
        saved = api.put_file(self.ctx, params, {'text': 'x = 2\n', 'version': file['version']})
        self.assertEqual((saved['text'], saved['problems']), ('x = 2\n', []))
        self.assertEqual(api.get_problems(self.ctx, params)['problems'], [])
        enabled = [(entry['name'], entry['status']) for entry in api.get_plugins(self.ctx, {})['plugins'] if entry['enabled']]
        self.assertEqual(enabled, [('python_syntax', 'ok')])



class NotifyTest(unittest.TestCase):
    def test_a_plugin_notification_reaches_the_page_on_one_line_cut_and_logged(self):
        sent, logged = [], []
        api = plugin_api.PluginAPI('demo', {}, report=lambda *args: None, on_log=lambda name, message: logged.append(message),
                                   on_notify=lambda name, text: sent.append((name, text)))
        api.notify('line one\nline two  ' + 'x' * 400)
        (name, text), = sent
        self.assertEqual(name, 'demo')
        self.assertTrue(text.startswith('line one line two x'))
        self.assertEqual(len(text), plugin_api.NOTIFY_CHARS)
        self.assertEqual(logged, [f'notified: {text}'])


class ToggleTest(unittest.TestCase):
    def test_every_shipped_plugin_is_listed_and_one_toggles_at_runtime(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            (folder / 'alpha.py').write_text('"""Alpha: the first.\n\nMore about it."""\nLOADED = True\n')
            (folder / 'beta.py').write_text('"""Beta."""\nraise RuntimeError("never imported while off")\n')
            changes = []
            plugins = Plugins(['alpha'], {}, 5, changes.append, folder=folder, user_folder=folder / 'plugins_user')
            listed = {entry['name']: entry for entry in plugins.catalogue()}
            self.assertEqual(listed['alpha']['enabled'], True)
            self.assertEqual(listed['alpha']['description'], 'Alpha: the first.\n\nMore about it.')
            self.assertEqual((listed['beta']['enabled'], listed['beta']['status'], listed['beta']['description']), (False, 'off', 'Beta.'))
            plugins.set_enabled('alpha', False)
            self.assertEqual(plugins.enabled(), [])
            plugins.set_enabled('beta', True)
            self.assertEqual(plugins.statuses()[0]['status'], 'unavailable')
            with self.assertRaises(ValueError):
                plugins.set_enabled('../etc', True)
            self.assertIn(None, changes)


class UserPluginsTest(unittest.TestCase):
    """plugins_user/ holds the user's own plugins: a name in `enabled` resolves there first (shadowing a shipped
    plugin of the same name), and the Plugins page lists them marked user."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.folder = root / 'plugins'
        self.user_folder = root / 'plugins_user'
        self.folder.mkdir()
        self.user_folder.mkdir()
        (self.folder / 'alpha.py').write_text('"""Shipped alpha."""\nMARK = "shipped"\n')
        (self.user_folder / 'alpha.py').write_text('"""User alpha."""\nMARK = "user"\n')
        (self.folder / 'beta.py').write_text('"""Shipped beta."""\n')
        (self.user_folder / 'mine.py').write_text('"""My own.\n\nMore."""\nfrom editor.plugin_api import Verdict\ndef before_save(file, text, api):\n    return Verdict(text=text + "# mine\\n")\n')
        self.changes = []

    def tearDown(self):
        self.tmp.cleanup()

    def plugins(self, *names):
        return Plugins(list(names), {}, 5, self.changes.append, folder=self.folder, user_folder=self.user_folder)

    def test_a_user_plugin_loads_and_shadows_a_shipped_one_of_the_same_name(self):
        plugins = self.plugins('alpha', 'mine')
        # alpha resolved to plugins_user/alpha.py: its docstring and module mark say so
        self.assertEqual(plugins.catalogue()[0]['name'], 'alpha')
        listed = {entry['name']: entry for entry in plugins.catalogue()}
        self.assertEqual(listed['alpha']['description'], 'User alpha.')
        self.assertTrue(listed['alpha']['user'])
        self.assertEqual(listed['beta']['user'], False)
        self.assertEqual((listed['mine']['enabled'], listed['mine']['user'], listed['mine']['description']), (True, True, 'My own.\n\nMore.'))
        self.assertEqual(listed['beta']['enabled'], False)
        log = [(line['plugin'], line['message']) for line in plugins.log()]
        self.assertTrue(any(name == 'alpha' and message.endswith('plugins_user/alpha.py') for name, message in log))
        # the user plugin's hook runs
        self.assertEqual(plugins.before_save(info(), 'x = 1\n')[0], 'x = 1\n# mine\n')

    def test_set_enabled_toggles_a_user_plugin_and_refuses_an_unknown_name(self):
        plugins = self.plugins('mine')
        self.assertEqual(plugins.enabled(), ['mine'])
        plugins.set_enabled('mine', False)
        self.assertEqual(plugins.enabled(), [])
        self.assertEqual([e for e in plugins.catalogue() if e['name'] == 'mine'][0]['status'], 'off')
        plugins.set_enabled('mine', True)
        self.assertEqual(plugins.enabled(), ['mine'])
        with self.assertRaises(ValueError):
            plugins.set_enabled('ghost', True)
        with self.assertRaises(ValueError):
            plugins.set_enabled('../etc', True)


class EnabledSettingTest(unittest.TestCase):
    def test_only_the_enabled_key_changes(self):
        from editor.settings import write_plugins_enabled
        with tempfile.TemporaryDirectory() as folder:
            user = Path(folder) / 'settings.user.toml'
            user.write_text('roots = ["~"]\n\n[plugins]\n# mine\nenabled = [\n    "a",\n    "b",\n]\ntimeout = 3\n\n[plugins.ruff]\nbinary = "x"\n')
            write_plugins_enabled(['a', 'c'], user)
            self.assertEqual(user.read_text(), 'roots = ["~"]\n\n[plugins]\n# mine\nenabled = ["a", "c"]\ntimeout = 3\n\n[plugins.ruff]\nbinary = "x"\n')
            other = Path(folder) / 'other.toml'
            other.write_text('roots = ["~"]\n')
            write_plugins_enabled(['a'], other)
            self.assertEqual(other.read_text(), 'roots = ["~"]\n\n[plugins]\nenabled = ["a"]\n')

if __name__ == '__main__':
    unittest.main()
