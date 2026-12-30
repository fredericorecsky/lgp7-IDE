import contextlib
import io
import unittest

from editor import requirements_check


class RequirementsCheckTest(unittest.TestCase):
    def test_reports_every_section_and_fails_without_the_venv(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            status = requirements_check.main(['--venv', '/nonexistent/venv', '--plugins-venv', '/nonexistent/plugins'])
        text = out.getvalue()
        self.assertEqual(status, 1)
        for section in ('The editor', 'Settings', 'Plugins'):
            self.assertIn(f'\n{section}\n', text)
        self.assertIn('-> ./lgp7 start', text)
        self.assertIn('uv.lock', text)
        shipped = {path.stem for path in (requirements_check.PROJECT / 'plugins').glob('*.py')}
        self.assertEqual(shipped - set(requirements_check.NEEDS), set(), 'a shipped plugin missing from requirements_check.NEEDS')


if __name__ == '__main__':
    unittest.main()
