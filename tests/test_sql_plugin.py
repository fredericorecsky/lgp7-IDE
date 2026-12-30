import tempfile
import unittest
from pathlib import Path

from editor.plugin_api import FileInfo
from editor.plugins import PLUGINS_DIR, Plugins
from tests import PLUGINS_VENV

PYTHON = PLUGINS_VENV / 'bin' / 'python'


def rows(sections):
    return dict(sections[0]['rows'])


@unittest.skipUnless(PYTHON.exists(), 'needs the plugins environment (uv sync --project plugins)')
class SqlPluginTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.plugins = Plugins(['sql'], {'sql': {'python': str(PYTHON)}}, 20, lambda file: None, folder=PLUGINS_DIR)

    def tearDown(self):
        self.tmp.cleanup()

    def file(self, text):
        path = Path(self.tmp.name) / 'q.sql'
        path.write_text(text)
        return FileInfo('w', 'q.sql', path, 'sql', False)

    def test_postgres_18_syntax_errors_at_their_place_and_meta_commands(self):
        text = "\\set ON_ERROR_STOP on\nCREATE TABLE t (a int, b int GENERATED ALWAYS AS (a * 2) VIRTUAL);\nUPDATE t SET a = 1 RETURNING old.a, new.a;\n"
        found = rows(self.plugins.file_info(self.file(text)))
        self.assertTrue(found['Parser'].startswith('PostgreSQL 18'))
        self.assertEqual((found['Syntax'], found['Statements'], found['Kinds']), ('parses', '2', 'CREATE × 1, UPDATE × 1'))
        broken = "SELECT 'é';\nSELECT a\n  FRM t;\n"
        problems = self.plugins.before_save(self.file(broken), broken)[1]
        self.assertEqual([(p['line'], p['column'], p['severity']) for p in problems], [(3, 6, 'error')])

    def test_placeholders_filled_and_templates_left_alone(self):
        found = rows(self.plugins.file_info(self.file('SELECT 1 FROM t WHERE id NOT IN ({ids});')))
        self.assertEqual((found['Syntax'], found['Placeholders']), ('parses', '{ids} (filled with an identifier for the parse)'))
        templated = 'SELECT * FROM {{ ref("x") }}'
        self.assertEqual(rows(self.plugins.file_info(self.file(templated)))['Syntax'], 'templated (Jinja/dbt): not checked until rendered')
        self.assertEqual(self.plugins.before_save(self.file(templated), templated)[1], [])


if __name__ == '__main__':
    unittest.main()
