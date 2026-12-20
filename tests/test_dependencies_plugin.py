import tempfile
import unittest
from pathlib import Path

from editor.plugin_api import FileInfo
from editor.plugins import PLUGINS_DIR, Plugins

ANSWERS = {
    'https://pypi.org/pypi/requests/json': {'info': {'version': '2.32.4'}, 'releases': {'2.32.4': [{'upload_time_iso_8601': '2026-01-01T00:00:00Z'}]}},
    'https://pypi.org/pypi/requests/2.19.0/json': {'vulnerabilities': [
        {'id': 'PYSEC-2018-28', 'aliases': ['CVE-2018-18074'], 'summary': '', 'details': '### Impact\nLeaks headers.', 'fixed_in': ['2.20.0']},
        {'id': 'GHSA-x84v-xcm2-53pg', 'aliases': ['CVE-2018-18074'], 'summary': 'Leaks headers', 'fixed_in': ['2.20.0']},
        {'id': 'OLD-1', 'aliases': [], 'summary': 'gone', 'fixed_in': [], 'withdrawn': '2020-01-01'},
    ]},
    'https://pypi.org/pypi/rich/json': {'info': {'version': '15.0.0'}, 'releases': {}},
    'https://pypi.org/pypi/django/json': {'info': {'version': '6.1.4'}, 'releases': {}},
    'https://pypi.org/pypi/django/6.1.4/json': {'vulnerabilities': []},
}


class DependenciesPluginTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.top = Path(self.tmp.name)
        self.plugins = Plugins(['dependencies'], {'dependencies': {'skip': ['internal-lib']}}, 10, lambda file: None, folder=PLUGINS_DIR)
        module = self.plugins._plugins[0].module
        self.asked = []
        module._get = lambda url, cache_seconds: self.asked.append(url) or ANSWERS.get(url, {'error': 'PyPI answered 404'})

    def tearDown(self):
        self.tmp.cleanup()

    def info(self, name, text):
        (self.top / name).write_text(text)
        return {s['title']: s['rows'] for s in self.plugins.file_info(FileInfo('w', name, self.top / name, None, False))}

    def test_requirements_with_includes_vulnerabilities_merged_and_skips(self):
        (self.top / 'more.txt').write_text('Django==6.1.4 \\\n    --hash=sha256:abc\n')
        found = self.info('requirements.txt', 'requests==2.19.0  # old\nrich>=13\ninternal-lib==1.0\n-r more.txt\ngit+https://example.invalid/x.git#egg=x\n')
        summary = dict(found['Dependencies'])
        self.assertEqual((summary['Packages'], summary['Vulnerable'], summary['Behind the latest']), ('5 (3 pinned exactly)', '1 package(s), 1 vulnerabilities', '1'))
        self.assertEqual(found['Vulnerabilities'], [['requests 2.19.0', 'CVE-2018-18074 (GHSA-x84v-xcm2-53pg, PYSEC-2018-28): fixed in 2.20.0. Leaks headers.']])
        packages = dict(found['Packages'])
        self.assertIn('not asked (skipped)', packages['internal-lib'])
        self.assertEqual(packages['Django'], '==6.1.4 · latest 6.1.4 · more.txt:1')
        self.assertFalse(any('internal-lib' in url for url in self.asked))

    def test_pyproject_and_other_files_ignored(self):
        found = self.info('pyproject.toml', '[project]\nname = "x"\ndependencies = ["requests==2.19.0"]\n[dependency-groups]\ndev = ["rich>=13"]\n')
        self.assertEqual([name for name, _ in found['Packages']], ['requests', 'rich'])
        self.assertEqual(self.info('notes.txt', 'requests==2.19.0'), {})


if __name__ == '__main__':
    unittest.main()
