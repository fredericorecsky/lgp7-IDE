import json
import shutil
import subprocess
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path

from editor.languages import language_of
from editor.plugin_api import FileInfo
from editor.plugins import PLUGINS_DIR, Plugins


def rows(sections, title):
    return dict(next(section for section in sections if section['title'] == title)['rows'])


def has_compose():
    """docker plus its compose plugin — distro docker (e.g. 20.10) ships the binary without `compose`."""
    if not shutil.which('docker'):
        return False
    return subprocess.run(['docker', 'compose', 'version'], capture_output=True).returncode == 0


def field(number, value):
    """A protobuf field: varint for an int, length-delimited for bytes."""
    def varint(n):
        out = b''
        while True:
            byte, n = n & 0x7F, n >> 7
            out += bytes([byte | (0x80 if n else 0)])
            if not n:
                return out
    if isinstance(value, int):
        return varint(number << 3) + varint(value)
    return varint(number << 3 | 2) + varint(len(value)) + value


def change(address, action, reason=0):
    inner = field(1, action) if action else b''
    body = field(8, b'provider["registry.terraform.io/hashicorp/aws"]') + field(9, inner + field(2, b'VALUE-NEVER-SHOWN')) + field(13, address.encode())
    return field(3, body + (field(12, reason) if reason else b''))


class InfraPluginsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        self.plugins = Plugins(['terraform', 'terraform_plan', 'dockerfile', 'compose', 'makefile', 'ssh_keys', 'archives'], {}, 20, lambda file: None, folder=PLUGINS_DIR)

    def tearDown(self):
        self.tmp.cleanup()

    def file(self, name, content, language):
        path = self.folder / name
        (path.write_bytes if isinstance(content, bytes) else path.write_text)(content)
        return FileInfo('w', name, path, language, False)

    def test_binary_plan_shows_actions_never_values(self):
        tfplan = (field(1, 3) + change('aws_s3_bucket.new', 1) + change('aws_iam_role.r', 6, 3) + change('aws_sqs_queue.old', 5, 4)
                  + change('aws_vpc.main', 0) + field(4, field(1, b'db_password') + field(2, field(1, 1) + field(2, b'SECRET-OUTPUT')) + field(3, 1))
                  + field(14, b'1.14.7'))
        path = self.folder / 'plan.out'
        with zipfile.ZipFile(path, 'w') as plan:
            plan.writestr('tfplan', tfplan)
            plan.writestr('tfstate', json.dumps({'serial': 7, 'terraform_version': '1.14.7', 'resources': [{'name': 'x', 'instances': [{'attributes': {'password': 'STATE-SECRET'}}]}]}))
            plan.writestr('tfconfig/m-/main.tf', 'resource "x" "y" {}')
        found = self.plugins.file_info(FileInfo('w', 'plan.out', path, None, False))
        self.assertEqual(rows(found, 'Terraform plan')['Summary'], '2 to add, 0 to change, 2 to destroy')
        changes = rows(found, 'Resource changes')
        self.assertEqual(changes['aws_iam_role.r'], 'replace (destroy first) (cannot update in place) · registry.terraform.io/hashicorp/aws')
        self.assertEqual(changes['aws_sqs_queue.old'], 'delete (no longer in configuration) · registry.terraform.io/hashicorp/aws')
        self.assertNotIn('aws_vpc.main', changes)
        self.assertEqual(rows(found, 'Output changes'), {'db_password': 'create · sensitive'})
        self.assertEqual(rows(found, 'Plan file')['State before'], 'serial 7, 1 resources, written by Terraform 1.14.7')
        for secret in ('VALUE-NEVER-SHOWN', 'SECRET-OUTPUT', 'STATE-SECRET'):
            self.assertNotIn(secret, str(found))

    def test_plan_text_with_colours(self):
        text = ('\x1b[0mTerraform will perform the following actions:\n\n  \x1b[1m# aws_s3_bucket.b\x1b[0m will be created\n'
                '  \x1b[1m# aws_iam_role.r\x1b[0m must be replaced\n\n\x1b[1mPlan:\x1b[0m 2 to add, 0 to change, 1 to destroy.\n')
        self.assertEqual(language_of('plan.out.txt', text), 'ansi')
        found = self.plugins.file_info(self.file('plan.out.txt', text, 'ansi'))
        self.assertEqual(rows(found, 'Terraform plan (text)')['Summary'], '2 to add, 0 to change, 1 to destroy.')
        self.assertEqual(rows(found, 'Resource changes'), {'aws_s3_bucket.b': 'create', 'aws_iam_role.r': 'replace'})
        self.assertEqual(self.plugins.file_info(self.file('notes.txt', 'just text', None)), [])

    def test_lock_file_is_read_not_run(self):
        lock = 'provider "registry.terraform.io/hashicorp/aws" {\n  version     = "5.100.0"\n  constraints = "~> 5.0"\n  hashes = [\n    "h1:abc=",\n    "zh:def",\n  ]\n}\n'
        found = self.plugins.file_info(self.file('.terraform.lock.hcl', lock, 'terraform'))
        self.assertEqual(rows(found, 'Locked providers'), {'registry.terraform.io/hashicorp/aws': '5.100.0 (constraints ~> 5.0); hashes: 1 h1, 1 zh'})

    @unittest.skipUnless(shutil.which('terraform'), 'needs terraform')
    def test_terraform_fmt_syntax_and_tfvars_values_hidden(self):
        broken = self.file('a.tf', 'resource "a" "b" {\n  x = \n}\n', 'terraform')
        _, problems = self.plugins.before_save(broken, broken.absolute.read_text())
        self.assertEqual([(p['line'], p['severity']) for p in problems], [(2, 'error')])
        ugly = self.file('b.tf', 'resource "a" "b" {\nx=1\n}\n', 'terraform')
        self.assertEqual(self.plugins.before_save(ugly, ugly.absolute.read_text())[1][0]['severity'], 'warning')
        tfvars = self.file('c.tfvars', 'password="hunter2"\n', 'terraform')
        found = self.plugins.file_info(tfvars)
        self.assertEqual(rows(found, 'Terraform')['Variables set'], 'password')
        self.assertNotIn('hunter2', str(found))

    def test_dockerfile(self):
        text = 'FROM python:3.13 AS build\nRUN <<EOF\nNOTANINSTRUCTION x\nEOF\nCMD [\'x\']\nFROMM y\n'
        found = self.plugins.before_save(self.file('Dockerfile', text, 'dockerfile'), text)[1]
        self.assertEqual([(p['line'], p['severity']) for p in found], [(5, 'error'), (6, 'error')])
        info = rows(self.plugins.file_info(self.file('Dockerfile', 'FROM node:22 AS web\nEXPOSE 3000\nENV A=1 B=2\nUSER app\n', 'dockerfile')), 'Dockerfile')
        self.assertEqual((info['Stages'], info['Exposed ports'], info['ENV names'], info['Runs as']), ('web ← node:22', '3000', 'A, B', 'app'))

    @unittest.skipUnless(has_compose(), 'needs docker compose')
    def test_compose_never_shows_environment(self):
        text = 'services:\n  web:\n    image: nginx:1.27\n    ports: ["8080:80"]\n    environment:\n      TOKEN: plain-secret\n'
        found = self.plugins.file_info(self.file('compose.yaml', text, 'yaml'))
        self.assertEqual(rows(found, 'Compose')['Service web'], 'nginx:1.27 · ports 8080:80')
        self.assertNotIn('plain-secret', str(found))
        self.assertEqual(self.plugins.file_info(self.file('other.yaml', text, 'yaml')), [])


    def test_makefile_targets_read_never_run(self):
        text = ('VENV := venv\n.PHONY: build test\ninclude common.mk\n\n# Build it all.\n# make build\nbuild: deps\n\tcc -o x x.c\n\tstrip x\n\n'
                'test: build ## Run the tests\n\t./x --test\n\n%.o: %.c\n\tcc -c $<\n\ndeps:\n')
        found = {s['title']: dict(s['rows']) for s in self.plugins.file_info(self.file('Makefile', text, 'shell'))}
        self.assertEqual(found['Makefile']['Default goal'], 'build (make with no target)')
        self.assertEqual((found['Makefile']['Variables'], found['Makefile']['Includes']), ('VENV', 'common.mk'))
        self.assertEqual(found['Targets'], {
            'build': 'Build it all. · needs deps · 2 commands · phony',
            'test': 'Run the tests · needs build · 1 command · phony',
            'deps': '— · no commands',
        })

    @unittest.skipUnless(shutil.which('ssh-keygen'), 'needs ssh-keygen')
    def test_ssh_keys_fingerprints_never_material(self):
        key = self.folder / 'id_test'
        subprocess.run(['ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-C', 'test@example', '-f', str(key)], check=True)
        public = {s['title']: dict(s['rows']) for s in self.plugins.file_info(FileInfo('w', 'id_test.pub', key.with_suffix('.pub'), None, False))}
        self.assertTrue(public['Key']['ED25519 256'].startswith('SHA256:'))
        private = self.plugins.file_info(FileInfo('w', 'id_test', key, None, False))
        self.assertEqual(dict(private[0]['rows'])['Passphrase'], 'none: the key is not encrypted')
        secret = key.read_text().split('-----')[2].split()[1][:24]
        self.assertNotIn(secret, str(private))
        self.assertEqual(self.plugins.file_info(self.file('notes.txt', 'nothing here', None)), [])

    def test_archives_list_without_extracting(self):
        with zipfile.ZipFile(self.folder / 'a.zip', 'w') as archive:
            archive.writestr('pkg/x.txt', 'x' * 10)
            archive.writestr('../evil.txt', 'e')
        found = {s['title']: dict(s['rows']) for s in self.plugins.file_info(FileInfo('w', 'a.zip', self.folder / 'a.zip', None, False))}
        self.assertEqual(found['Zip']['Entries'], '2 files, 0 folders')
        self.assertIn('../evil.txt', found['Zip']['Unsafe paths'])
        self.assertFalse((self.folder / 'pkg').exists())
        (self.folder / 'n.txt').write_text('n')
        with tarfile.open(self.folder / 't.tgz', 'w:gz') as archive:
            archive.add(self.folder / 'n.txt', arcname='n.txt')
        tar = {s['title']: dict(s['rows']) for s in self.plugins.file_info(FileInfo('w', 't.tgz', self.folder / 't.tgz', None, False))}
        self.assertEqual((tar['Tar']['Format'], tar['Tar']['Entries']), ('tar (gzip)', '1 files, 0 folders, 0 links'))

if __name__ == '__main__':
    unittest.main()
