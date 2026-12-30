import subprocess
import tempfile
import unittest
from pathlib import Path

from editor.plugin_api import FileInfo
from editor.plugins import PLUGINS_DIR, Plugins
from tests import PLUGINS_VENV

RUFF = PLUGINS_VENV / 'bin' / 'ruff'


@unittest.skipUnless(RUFF.exists(), 'needs the plugins environment (uv sync --project plugins)')
class RuffPluginTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.top = Path(self.tmp.name).resolve()
        run = lambda *args: subprocess.run(['git', '-C', str(self.top), *args], check=True, capture_output=True)  # noqa: E731
        run('init', '-q')
        (self.top / 'pkg').mkdir()
        (self.top / 'pkg' / '__init__.py').write_text('')
        (self.top / 'pkg' / 'm.py').write_text('import os, sys\n')
        run('add', '.')
        run('-c', 'user.name=t', '-c', 'user.email=t@example.com', 'commit', '-qm', 'first')
        self.plugins = self.make({})  # no binary set: the plugins environment's ruff (plugins/.venv) is the fallback

    def tearDown(self):
        self.tmp.cleanup()

    def make(self, settings):
        return Plugins(['ruff'], {'ruff': settings}, 20, lambda file: None, folder=PLUGINS_DIR)

    def file(self):
        return FileInfo('w', 'pkg/m.py', self.top / 'pkg' / 'm.py', 'python', False)

    def test_quiet_without_a_ruff_configuration(self):
        self.assertEqual(self.plugins.before_save(self.file(), 'import os, sys\n')[1], [])
        self.assertEqual(self.plugins.file_info(self.file()), [])

    def test_changed_lines_only_by_default_and_the_info(self):
        (self.top / 'pyproject.toml').write_text('[tool.ruff]\nline-length = 100\n[tool.ruff.lint]\nselect = ["E", "F", "B"]\n')
        text = 'import os, sys\n\n\ndef f(x=[]):\n    return x\n'
        found = self.plugins.before_save(self.file(), text)[1]
        self.assertEqual([(p['line'], p['severity'], p['message'][:4]) for p in found], [(4, 'warning', 'B006')])
        everything = self.make({'binary': str(RUFF), 'scope': 'file'}).before_save(self.file(), text)[1]
        self.assertEqual(sorted({p['message'][:4] for p in everything}), ['B006', 'E401', 'F401'])
        info = dict(self.plugins.file_info(self.file())[0]['rows'])
        self.assertEqual(info['Configuration'], 'pyproject.toml')
        self.assertTrue(info['Ruff'].startswith('0.') and 'plugins environment' in info['Ruff'])
        self.assertFalse((self.top / '.ruff_cache').exists())

    def test_fix_only_what_touches_the_selection(self):
        (self.top / 'pyproject.toml').write_text('[tool.ruff.lint]\nselect = ["E", "F", "I"]\n')
        self.assertEqual(self.plugins.actions(self.file()), [{'plugin': 'ruff', 'name': 'fix', 'label': 'Ruff: fix the selection'}])
        text = 'import sys\nimport os\n\nx = 1\n'
        self.assertEqual(self.plugins.run_action('ruff', 'fix', self.file(), text, (2, 2)), 'import sys\n\nx = 1\n')
        self.assertEqual(self.plugins.run_action('ruff', 'fix', self.file(), text, None), '\nx = 1\n')
        self.assertIsNone(self.plugins.run_action('ruff', 'fix', self.file(), 'x = 1\n', (1, 1)))

    def test_the_worktree_venv_ruff_comes_first(self):
        (self.top / 'ruff.toml').write_text('line-length = 100\n')
        (self.top / 'venv' / 'bin').mkdir(parents=True)
        (self.top / 'venv' / 'bin' / 'ruff').symlink_to(RUFF)
        info = dict(self.plugins.file_info(self.file())[0]['rows'])
        self.assertIn('from the worktree venv', info['Ruff'])


if __name__ == '__main__':
    unittest.main()
