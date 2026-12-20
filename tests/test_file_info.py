import shutil
import struct
import subprocess
import tempfile
import unittest
import zlib
from pathlib import Path

from editor import api
from editor.api import Context
from editor.plugin_api import FileInfo
from editor.plugins import PLUGINS_DIR, Plugins
from editor.session import Session
from editor.settings import Settings
from editor.worktrees import Worktrees


def rows(sections, title):
    return dict(next(section for section in sections if section['title'] == title)['rows'])


def png(width, height):
    chunk = lambda kind, body: struct.pack('>I', len(body)) + kind + body + struct.pack('>I', zlib.crc32(kind + body))  # noqa: E731
    ihdr = struct.pack('>IIBBBBB', width, height, 8, 6, 0, 0, 0)
    return b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', ihdr) + chunk(b'tEXt', b'Comment\0hello') + chunk(b'IDAT', zlib.compress(b'\0' * (width * 4 + 1) * height)) + chunk(b'IEND', b'')


def jpeg_with_exif():
    entries = [(0x010F, 2, 6, b'Maker\0'), (0x0112, 3, 1, struct.pack('<HH', 6, 0))]
    ifd = struct.pack('<H', len(entries))
    data_area, data_offset = b'', 8 + 2 + 12 * len(entries) + 4
    for tag, kind, count, value in entries:
        if len(value) <= 4:
            ifd += struct.pack('<HHI', tag, kind, count) + value.ljust(4, b'\0')
        else:
            ifd += struct.pack('<HHII', tag, kind, count, data_offset + len(data_area))
            data_area += value
    tiff = b'II*\0' + struct.pack('<I', 8) + ifd + struct.pack('<I', 0) + data_area
    app1 = b'Exif\0\0' + tiff
    sof = struct.pack('>BHHB', 8, 120, 160, 3) + b'\x01\x11\x00\x02\x11\x00\x03\x11\x00'
    segment = lambda marker, body: b'\xff' + bytes([marker]) + struct.pack('>H', len(body) + 2) + body  # noqa: E731
    return b'\xff\xd8' + segment(0xE1, app1) + segment(0xC0, sof) + segment(0xDA, b'\x00' * 10)


class FileInfoPluginsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        self.plugins = Plugins(['python_syntax', 'images', 'pdf', 'certificates', 'web'], {}, 15, lambda file: None, folder=PLUGINS_DIR)

    def tearDown(self):
        self.tmp.cleanup()

    def info(self, name, content, language=None):
        path = self.folder / name
        path.write_bytes(content if isinstance(content, bytes) else content.encode())
        return self.plugins.file_info(FileInfo('main', name, path, language, False))

    def test_each_plugin_only_for_its_files(self):
        self.assertEqual([s['plugin'] for s in self.info('a.png', png(3, 2))], ['images', 'images'])
        self.assertEqual([s['plugin'] for s in self.info('a.py', 'x = 1\n', 'python')], ['python_syntax'])
        self.assertEqual(self.info('notes.txt', 'text'), [])

    def test_images(self):
        sections = self.info('a.png', png(3, 2))
        self.assertEqual(rows(sections, 'PNG')['Size'], '3 × 2 px')
        self.assertEqual(sections[1]['text'], 'Comment: hello')
        gif = b'GIF89a' + struct.pack('<HHBBB', 4, 5, 0, 0, 0) + b'\x2c' + b'\0' * 8 + b'\0' + b'\x02\x01\x00\x00' + b'\x3b'
        self.assertEqual(rows(self.info('a.gif', gif), 'GIF'), {'Version': '89a', 'Size': '4 × 5 px', 'Frames': '1'})
        jpeg = self.info('a.jpg', jpeg_with_exif())
        self.assertEqual(rows(jpeg, 'JPEG')['Size'], '160 × 120 px')
        self.assertEqual(rows(jpeg, 'EXIF'), {'Camera make': 'Maker', 'Orientation': 'rotated 90° right'})

    def test_python_and_web(self):
        python = rows(self.info('m.py', '"""Doc line."""\nimport os\nclass A:\n    def f(self): pass\n', 'python'), 'Python')
        self.assertEqual((python['Syntax'], python['Classes'], python['Imports'], python['Docstring']), ('compiles', '1', 'os', 'Doc line.'))
        css = rows(self.info('s.css', ':root { --x: #fff; }\na, b { color: red !important; }\n', 'css'), 'CSS')
        self.assertEqual((css['Rules'], css['Selectors'], css['Custom properties'], css['!important']), ('2', '3', '1', '1'))
        js = rows(self.info('m.js', "import { a } from './a.js';\nexport const f = () => 1;\n", 'javascript'), 'JavaScript')
        self.assertEqual((js['Imports from'], js['Module']), ('./a.js', 'yes (import/export)'))

    def test_pdf_without_pdfinfo(self):
        plugins = Plugins(['pdf'], {'pdf': {'binary': '/nonexistent/pdfinfo'}}, 15, lambda file: None, folder=PLUGINS_DIR)
        path = self.folder / 'a.pdf'
        path.write_bytes(b'%PDF-1.7\n1 0 obj << /Type /Page >> endobj\n2 0 obj << /Type /Pages >> endobj\n')
        found = rows(plugins.file_info(FileInfo('main', 'a.pdf', path, None, False)), 'PDF')
        self.assertEqual((found['PDF version'], found['Pages (approximate)'], found['Encrypted']), ('1.7', '1', 'no'))

    @unittest.skipUnless(shutil.which('openssl'), 'needs openssl')
    def test_certificate_request_and_private_key_on_a_brainpool_curve(self):
        key, cert, csr = self.folder / 'k.pem', self.folder / 'c.crt', self.folder / 'r.csr'
        run = lambda *args: subprocess.run(['openssl', *args], check=True, capture_output=True)  # noqa: E731
        run('genpkey', '-algorithm', 'EC', '-pkeyopt', 'ec_paramgen_curve:brainpoolP256r1', '-out', str(key))
        run('req', '-new', '-x509', '-key', str(key), '-subj', '/CN=test.example', '-days', '30', '-addext', 'subjectAltName=DNS:test.example', '-out', str(cert))
        run('req', '-new', '-key', str(key), '-subj', '/CN=test.example', '-out', str(csr))
        certificate = rows(self.plugins.file_info(FileInfo('main', 'c.crt', cert, 'pem', False)), 'Certificate')
        self.assertEqual((certificate['Subject'], certificate['Curve'], certificate['Self-signed']), ('CN=test.example', 'brainpoolP256r1', 'yes (subject is the issuer)'))
        self.assertIn(certificate['Days left'], ('29', '30'))
        self.assertEqual(certificate['X509v3 Subject Alternative Name'], 'DNS:test.example')
        request = rows(self.plugins.file_info(FileInfo('main', 'r.csr', csr, 'pem', False)), 'Certificate Request')
        self.assertEqual((request['Self-signature'], request['Curve']), ('verifies', 'brainpoolP256r1'))
        for inform, name in (('PEM', 'c.p7b'), ('DER', 'd.p7b')):
            run('crl2pkcs7', '-nocrl', '-certfile', str(cert), '-outform', inform, '-out', str(self.folder / name))
            bundle = self.plugins.file_info(FileInfo('main', name, self.folder / name, 'pem', False))
            summary = rows(bundle, 'PKCS #7')
            self.assertEqual((summary['Format'], summary['Certificates'], summary['Chain (leaf first)'], summary['Ends in']),
                             (inform, '1', 'test.example', 'a self-signed root'))
            self.assertEqual(rows(bundle, 'Certificate 1 of 1')['Curve'], 'brainpoolP256r1')
        private = self.plugins.file_info(FileInfo('main', 'k.pem', key, 'pem', False))
        self.assertEqual(rows(private, 'Private Key')['Curve'], 'brainpoolP256r1')
        self.assertNotIn('priv:', str(private))


class FileInfoApiTest(unittest.TestCase):
    def test_general_sections_and_the_plugins(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            repo = root / 'main'
            repo.mkdir()
            subprocess.run(['git', 'init', '-q', str(repo)], check=True)
            (repo / 'a.py').write_text('x = (\n')
            settings = Settings(root=root, max_depth=1, exclude=frozenset(), directories=(), port=8765, max_text_bytes=10000)
            plugins = Plugins(['python_syntax'], {}, 5, lambda file: None, folder=PLUGINS_DIR)
            ctx = Context(settings=settings, worktrees=Worktrees(root, 1, frozenset()), session=Session(), plugins=plugins)
            found = api.get_file_info(ctx, {'w': 'main', 'path': 'a.py'})
        self.assertEqual([section['title'] for section in found['general']], ['File', 'Text', 'Git'])
        self.assertEqual(rows(found['general'], 'File')['Language'], 'python')
        self.assertEqual(rows(found['general'], 'Git')['Status'], 'untracked')
        self.assertTrue(rows(found['plugins'], 'Python')['Syntax'].startswith('line 1'))


if __name__ == '__main__':
    unittest.main()
