import struct
import tempfile
import unittest
import zipfile
from pathlib import Path

from editor.plugin_api import FileInfo
from editor.plugins import PLUGINS_DIR, Plugins
from tests import PLUGINS_VENV

FIXTURES = Path(__file__).resolve().parent / 'fixtures'
PLUGINS_PYTHON = PLUGINS_VENV / 'bin' / 'python'

WSDL = """<?xml version="1.0" encoding="UTF-8"?>
<!-- Version: 1.2 -->
<wsdl:definitions name="Shop" targetNamespace="urn:shop" xmlns:wsdl="http://schemas.xmlsoap.org/wsdl/"
  xmlns:soap="http://schemas.xmlsoap.org/wsdl/soap/" xmlns:tns="urn:shop" xmlns:xsd="http://www.w3.org/2001/XMLSchema">
  <wsdl:types><xsd:schema targetNamespace="urn:shop"><xsd:element name="Order"/></xsd:schema></wsdl:types>
  <wsdl:message name="OrderRequest"/><wsdl:message name="OrderResponse"/>
  <wsdl:portType name="ShopPort"><wsdl:operation name="Place">
    <wsdl:input message="tns:OrderRequest"/><wsdl:output message="tns:OrderResponse"/></wsdl:operation></wsdl:portType>
  <wsdl:binding name="ShopBinding" type="tns:ShopPort"><soap:binding style="document" transport="http://schemas.xmlsoap.org/soap/http"/></wsdl:binding>
  <wsdl:service name="ShopService"><wsdl:port name="ShopPort" binding="tns:ShopBinding">
    <soap:address location="https://shop.example/soap"/></wsdl:port></wsdl:service>
</wsdl:definitions>
"""


def npy(descr, shape):
    header = repr({'descr': descr, 'fortran_order': False, 'shape': shape}).encode()
    header += b' ' * (63 - (10 + len(header)) % 64) + b'\n'
    return b'\x93NUMPY\x01\x00' + struct.pack('<H', len(header)) + header + b'\0' * 8


class DataPluginsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        names = ['numpy_files', 'parquet', 'json_files', 'xml_files', 'csv_files', 'images', 'certificates']
        self.plugins = Plugins(names, {}, 20, lambda file: None, folder=PLUGINS_DIR)

    def tearDown(self):
        self.tmp.cleanup()

    def info(self, name, content, language=None):
        path = self.folder / name
        (path.write_bytes if isinstance(content, bytes) else path.write_text)(content)
        return {s['title']: dict(s['rows']) for s in self.plugins.file_info(FileInfo('w', name, path, language, False))}

    def test_numpy_headers_without_numpy(self):
        found = self.info('a.npy', npy('<f8', (3, 4)))['NumPy array (.npy)']
        self.assertEqual((found['dtype'], found['Shape'], found['Data']), ('float64, little-endian', '3 × 4 (12 elements)', '96 bytes'))
        with zipfile.ZipFile(self.folder / 'b.npz', 'w', zipfile.ZIP_DEFLATED) as archive:
            archive.writestr('x.npy', npy('<i4', (2, 5)))
            archive.writestr('o.npy', npy('|O', (2,)))
        found = {s['title']: dict(s['rows']) for s in self.plugins.file_info(FileInfo('w', 'b.npz', self.folder / 'b.npz', None, False))}
        self.assertEqual(found['Array x']['dtype'], 'int32, little-endian')
        self.assertIn('allow_pickle', found['Array o']['Loading'])

    def test_parquet_footer(self):
        found = {s['title']: dict(s['rows']) for s in self.plugins.file_info(FileInfo('w', 'sample.parquet', FIXTURES / 'sample.parquet', None, False))}
        self.assertEqual((found['Parquet']['Rows'], found['Parquet']['Compression']), ('3', 'zstd'))
        self.assertTrue(found['Parquet']['Row groups'].startswith('2 '))
        self.assertEqual(found['Schema']['when'], 'TIMESTAMP (ns) (INT64) · optional')
        self.assertEqual(found['Schema']['tags.list.element'], 'STRING (BYTE_ARRAY) · optional')

    def test_parquet_table_first_rows(self):
        file = FileInfo('w', 'sample.parquet', FIXTURES / 'sample.parquet', None, False)
        table = self.plugins.table(file, 200)
        self.assertEqual([column['name'] for column in table['columns']], ['id', 'name', 'when', 'price'])
        self.assertEqual(table['total'], 3)
        self.assertEqual([row[0] for row in table['rows']], [1, 2, 3])
        self.assertEqual(table['rows'][0][1], 'a')
        self.assertIsNone(table['rows'][1][1])  # a null cell
        self.assertTrue(table['rows'][0][2].startswith('2026-01-01'))  # TIMESTAMP (ns) as text
        self.assertIn('nested columns not shown: tags.list.element', table['note'])
        limited = self.plugins.table(file, 2)
        self.assertEqual(len(limited['rows']), 2)
        self.assertIn('first 2 of 3 rows', limited['note'])

    def test_svg_info(self):
        found = self.info('icon.svg', (FIXTURES / 'sample.svg').read_bytes(), 'xml')
        svg = found['SVG image']
        self.assertEqual((svg['Size'], svg['viewBox']), ('120 × 60', '0 0 120 60'))
        self.assertEqual(svg['Title'], 'Sample')
        self.assertIn('1 rect', svg['Elements'])
        self.assertIn('not well-formed', self.info('broken.svg', b'<svg><rect>', 'xml')['SVG image']['XML'])

    def test_json_with_comments_lines_and_errors(self):
        self.assertEqual(self.info('tsconfig.json', '{\n  // comment\n  "a": [1, 2,],\n}\n', 'json')['JSON']['Keys'], '1: a')
        self.assertIn('line 2', self.info('bad.json', '{\n  "a": 1,,\n}', 'json')['JSON']['Syntax'])
        found = self.info('r.jsonl', '{"a": 1}\nnot json\n{"b": 2}\n')['JSON']
        self.assertEqual((found['Records'], found['Invalid lines']), ('3', '1'))

    def test_wsdl_and_well_formedness(self):
        found = self.info('shop.wsdl', WSDL, 'xml')
        self.assertEqual(found['WSDL']['Service ShopService · port ShopPort'], 'https://shop.example/soap · binding tns:ShopBinding')
        self.assertTrue(found['WSDL']['Binding ShopBinding'].startswith('SOAP 1.1, document style'))
        self.assertEqual(found['Operations']['ShopPort.Place'], 'input tns:OrderRequest · output tns:OrderResponse')
        self.assertEqual(found['Inline schema']['Target namespace'], 'urn:shop')
        self.assertTrue(found['XML']['Well-formed'] == 'yes')
        self.assertTrue(self.info('bad.xml', '<a x=1/>', 'xml')['XML']['Well-formed'].startswith('no: line 1'))
        self.assertEqual(self.info('bomb.xml', '<!DOCTYPE a [<!ENTITY x "y">]><a>&x;</a>', 'xml')['XML']['Read'], 'declares entities: not expanded (safety)')

    def test_csv_webp_and_modulus(self):
        found = self.info('t.csv', 'id,name\n1,a\n2,\n3,c,extra\n')['CSV']
        self.assertEqual((found['Columns'], found['Empty cells'], found['Uneven rows']), ('2', '1', '1: rows 4'))
        lossless = b'RIFF' + struct.pack('<I', 20) + b'WEBPVP8L' + struct.pack('<I', 5) + b'\x2f' + struct.pack('<I', (99) | (49 << 14))
        self.assertEqual(self.info('i.webp', lossless)['WebP']['Size'], '100 × 50 px')
        for name in ('current.crt.modulus', 'current.key.modulus'):
            (self.folder / name).write_text('6994c3e4390908164147ed2786d34be3\n')
        (self.folder / 'current.csr.modulus').write_text('00000000000000000000000000000000\n')
        found = self.info('current.key.modulus', (self.folder / 'current.key.modulus').read_text())['Modulus']
        self.assertTrue(found['Set'].startswith('current: MISMATCH'))
        self.assertEqual(found['current.crt.modulus'], 'matches')

    @unittest.skipUnless(PLUGINS_PYTHON.exists(), 'needs the plugins environment (uv sync --project plugins)')
    def test_yaml_lint(self):
        plugins = Plugins(['yaml_lint'], {'yaml_lint': {'python': str(PLUGINS_PYTHON)}}, 20, lambda file: None, folder=PLUGINS_DIR)
        path = self.folder / 'w.yml'
        path.write_text('on: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n')
        found = dict(plugins.file_info(FileInfo('w', 'w.yml', path, 'yaml', False))[0]['rows'])
        self.assertEqual((found['Syntax'], found['Looks like']), ('parses', 'a GitHub Actions workflow'))
        broken = 'a: [1, 2\nb: 3\n'
        plugins.emit('file.changed', FileInfo('w', 'w.yml', path, 'yaml', False), text=broken)
        plugins.wait_idle()
        self.assertEqual([p['severity'] for p in plugins.problems('w', 'w.yml')][:1], ['error'])


if __name__ == '__main__':
    unittest.main()
