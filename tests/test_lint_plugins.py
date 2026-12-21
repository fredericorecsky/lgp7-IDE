"""The syntax/info plugins that run an external tool (golang, c_cpp, lua, helm, k8s_yaml, kotlin, android) and
the shared diagnostics parser (editor/lint.py). Tools that are not installed: the plugin's check() says why and
it never runs — tested either way, whichever the machine has. helm/kubectl/gcc tests skip without the tool."""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from editor import api
from editor.api import Context
from editor.lint import parse_diagnostics
from editor.plugin_api import FileInfo, Problem
from editor.plugins import PLUGINS_DIR, Plugins
from editor.settings import Settings
from editor.worktrees import Worktrees

FIXTURES = Path(__file__).resolve().parent / 'fixtures'

BAD_C = 'int main() { return x + ; }\n'
GOOD_C = '#include <stdio.h>\nint main(void){int a=1; return 0;}\n'
MANIFEST = '''<?xml version="1.0" encoding="utf-8"?>
<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="me.example.app">
  <uses-permission android:name="android.permission.CAMERA"/>
  <application><activity android:name=".MainActivity"/></application>
</manifest>
'''
GRADLE_KTS = '''plugins { id("com.android.application") }
android {
  namespace = "me.example.app"
  compileSdk = 36
  defaultConfig { minSdk = 29; targetSdk = 36 }
}
'''
CHART_YAML = 'apiVersion: v2\nname: demo\nversion: 0.1.0\n'
BAD_TEMPLATE = 'apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: bad\ndata:\n  a: "{{ .Values.x }"\n'
GOOD_TEMPLATE = 'apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: ok\n'


def make_plugins(*names):
    plugins = Plugins(list(names), {}, 60, lambda file: None, folder=PLUGINS_DIR)
    plugins.wait_idle()
    return plugins


def problems_of(plugins, folder, name, text, language):
    path = folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    plugins.emit('file.changed', FileInfo('w', name, path, language, False), text=text)
    plugins.wait_idle()
    return plugins.problems('w', name)


class ParseDiagnosticsTest(unittest.TestCase):
    def test_the_common_shapes(self):
        self.assertEqual(parse_diagnostics('<stdin>:1:21: error: ‘x’ undeclared\n<stdin>:1:21: note: each undeclared\n'),
                         [Problem(line=1, column=21, message='‘x’ undeclared', severity='error')])
        found = parse_diagnostics('/tmp/x/source.kt:3:7: warning: unused\n/tmp/x/source.kt:4:1: error: unresolved\n')
        self.assertEqual([(p.line, p.column, p.severity) for p in found], [(3, 7, 'warning'), (4, 1, 'error')])
        found = parse_diagnostics('<standard input>:2:5: expected declaration\n')
        self.assertEqual([(p.line, p.column, p.severity) for p in found], [(2, 5, 'error')])  # gofmt: no severity word
        found = parse_diagnostics("luac: source.lua:3: syntax error near 'x'\n")
        self.assertEqual([(p.line, p.message) for p in found], [(3, "syntax error near 'x'")])
        self.assertEqual(parse_diagnostics('In file included from -:1:\nIn function ‘main’:\n'), [])


class C_CPP_Test(unittest.TestCase):
    def setUp(self):
        if not any(shutil.which(name) for name in ('gcc', 'clang', 'cc')):
            self.skipTest('no C compiler installed')
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        self.plugins = make_plugins('c_cpp')

    def tearDown(self):
        self.tmp.cleanup()

    def test_syntax_errors_and_warnings(self):
        found = problems_of(self.plugins, self.folder, 'bad.c', BAD_C, 'c')
        self.assertTrue(any(p['severity'] == 'error' and p['line'] == 1 for p in found))
        found = problems_of(self.plugins, self.folder, 'good.c', GOOD_C, 'c')
        self.assertTrue(all(p['severity'] == 'warning' for p in found))
        info = self.plugins.file_info(FileInfo('w', 'good.c', self.folder / 'good.c', 'c', False))
        self.assertEqual(info[0]['title'], 'C/C++')


class MissingToolTest(unittest.TestCase):
    def test_check_says_why_without_the_tool(self):
        plugins = make_plugins('golang', 'lua', 'kotlin')
        statuses = {status['name']: (status['status'], status['message']) for status in plugins.statuses()}
        for name, tool in [('golang', 'gofmt'), ('lua', 'luac'), ('kotlin', 'kotlinc')]:
            if shutil.which(tool):
                self.assertEqual(statuses[name][0], 'ok', f'{tool} is installed here')
            else:
                self.assertEqual(statuses[name][0], 'unavailable')
                self.assertIn(tool, statuses[name][1])


class HelmTest(unittest.TestCase):
    def setUp(self):
        if not shutil.which('helm'):
            self.skipTest('no helm installed')
        self.tmp = tempfile.TemporaryDirectory()
        chart = Path(self.tmp.name) / 'demo'
        (chart / 'templates').mkdir(parents=True)
        (chart / 'Chart.yaml').write_text(CHART_YAML)
        (chart / 'templates' / 'bad.yaml').write_text(BAD_TEMPLATE)
        (chart / 'templates' / 'ok.yaml').write_text(GOOD_TEMPLATE)
        self.chart = chart
        self.plugins = make_plugins('helm')

    def tearDown(self):
        self.tmp.cleanup()

    def problems(self, name):
        path = self.chart / name
        self.plugins.emit('file.read', FileInfo('w', f'demo/{name}', path, 'yaml', False))
        self.plugins.wait_idle()
        return self.plugins.problems('w', f'demo/{name}')

    def test_template_parse_error_maps_to_the_file_line(self):
        found = self.problems('templates/bad.yaml')
        self.assertTrue(any(p['line'] == 6 and p['severity'] == 'error' for p in found), found)
        self.assertEqual(self.problems('templates/ok.yaml'), [])
        chart_problems = self.problems('Chart.yaml')
        self.assertTrue(any('bad.yaml' in p['message'] for p in chart_problems), chart_problems)

    def test_chart_info(self):
        info = self.plugins.file_info(FileInfo('w', 'demo/Chart.yaml', self.chart / 'Chart.yaml', 'yaml', False))
        rows = dict(info[0]['rows'])
        self.assertEqual(rows['Chart'], 'demo 0.1.0 (v2)')
        self.assertIn('templates/bad.yaml', rows['Templates'])


class K8sYamlTest(unittest.TestCase):
    def setUp(self):
        if not shutil.which('kubectl'):
            self.skipTest('no kubectl installed')
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        self.plugins = make_plugins('k8s_yaml')

    def tearDown(self):
        self.tmp.cleanup()

    def test_templated_yaml_is_skipped(self):
        found = problems_of(self.plugins, self.folder, 't.yaml', BAD_TEMPLATE, 'yaml')
        self.assertEqual(found, [])

    def test_info_lists_resources(self):
        path = self.folder / 'cm.yaml'
        path.write_text('apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: cm\n')
        info = self.plugins.file_info(FileInfo('w', 'cm.yaml', path, 'yaml', False))
        rows = dict(info[0]['rows'])
        self.assertEqual(rows['Resources'], '1: v1 ConfigMap cm')


class AndroidTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        (self.folder / 'app/src/main').mkdir(parents=True)
        (self.folder / 'app/src/main/AndroidManifest.xml').write_text(MANIFEST)
        (self.folder / 'app/build.gradle.kts').write_text(GRADLE_KTS)
        (self.folder / 'gradlew').write_text('#!/bin/sh\n')
        self.plugins = make_plugins('android')

    def tearDown(self):
        self.tmp.cleanup()

    def test_manifest(self):
        info = self.plugins.file_info(FileInfo('w', 'app/src/main/AndroidManifest.xml', self.folder / 'app/src/main/AndroidManifest.xml', 'xml', False))
        rows = dict(info[0]['rows'])
        self.assertEqual(rows['Package'], 'me.example.app')
        self.assertIn('android.permission.CAMERA', rows['Permissions'])
        self.assertIn('1 activity', rows['Components'])

    def test_gradle_kts(self):
        info = self.plugins.file_info(FileInfo('w', 'app/build.gradle.kts', self.folder / 'app/build.gradle.kts', 'kotlin', False))
        rows = dict(info[0]['rows'])
        self.assertEqual(rows['Namespace'], 'me.example.app')
        self.assertEqual((rows['minSdk'], rows['targetSdk'], rows['compileSdk']), ('29', '36', '36'))
        self.assertIn('gradlew', rows['Gradle wrapper'])

    def test_other_files_are_ignored(self):
        self.assertEqual(self.plugins.file_info(FileInfo('w', 'MainActivity.kt', self.folder / 'MainActivity.kt', 'kotlin', False)), [])


class ApiTableTest(unittest.TestCase):
    def test_file_flag_and_table_route(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder).resolve()
            repo = folder / 'repo'
            repo.mkdir()
            subprocess.run(['git', 'init', '-q', str(repo)], check=True)
            shutil.copy(FIXTURES / 'sample.parquet', repo / 'sample.parquet')
            (repo / 'notes.txt').write_text('plain text\n')
            settings = Settings(root=folder, max_depth=1, exclude=frozenset(), directories=(), port=8765, max_text_bytes=10000)
            plugins = make_plugins('parquet')
            ctx = Context(settings=settings, worktrees=Worktrees(folder, 1, frozenset()), plugins=plugins)
            file = api.get_file(ctx, {'w': 'repo', 'path': 'sample.parquet'})
            self.assertEqual(file['kind'], 'binary')
            self.assertTrue(file['table'])
            table = api.get_table(ctx, {'w': 'repo', 'path': 'sample.parquet', 'limit': '2'})
            self.assertEqual([column['name'] for column in table['columns']], ['id', 'name', 'when', 'price'])
            self.assertEqual(len(table['rows']), 2)
            self.assertEqual(table['total'], 3)
            self.assertNotIn('table', api.get_file(ctx, {'w': 'repo', 'path': 'notes.txt'}))  # text files carry no flag
            with self.assertRaises(KeyError):
                api.get_table(ctx, {'w': 'repo', 'path': 'notes.txt'})


if __name__ == '__main__':
    unittest.main()
