"""NumPy files: the arrays a .npy or .npz holds, read from their headers with the standard library (numpy is not
needed, and no array is loaded).

Per array: dtype (in words, byte order), shape, element count, the size of its data, C or Fortran order, the
format version. An object array is flagged: loading it would unpickle (np.load refuses it unless
allow_pickle=True). An .npz is a zip of .npy: each member's header is read, compressed or not.
Settings: none.
"""

import ast
import struct
import zipfile
from math import prod

from editor.plugin_api import Section

EXTENSIONS = {'npy', 'npz'}
MAGIC = b'\x93NUMPY'
KINDS = {
    'b': 'bool', 'i': 'int', 'u': 'uint', 'f': 'float', 'c': 'complex', 'U': 'unicode string', 'S': 'bytes',
    'O': 'Python object', 'M': 'datetime64', 'm': 'timedelta64', 'V': 'raw bytes',
}
ORDERS = {'<': 'little-endian', '>': 'big-endian', '|': 'no byte order', '=': 'native order'}


def _header(stream):
    """(header dict, version, header bytes) of an .npy stream, or None when it is not one."""
    start = stream.read(10)
    if not start.startswith(MAGIC):
        return None
    major, minor = start[6], start[7]
    if major == 1:
        length = struct.unpack('<H', start[8:10])[0]
    else:
        length = struct.unpack('<I', start[8:10] + stream.read(2))[0]
    if length > 1_000_000:
        return None
    text = stream.read(length).decode('latin-1' if major < 3 else 'utf-8')
    return ast.literal_eval(text), f'{major}.{minor}', 10 + length + (2 if major > 1 else 0)


def _dtype(descr):
    """A dtype string in words: '<f8' -> 'float64, little-endian'."""
    if isinstance(descr, list):
        fields = ', '.join(f'{field[0]}: {_dtype(field[1])}' for field in descr)
        return f'structured ({fields})'
    order, kind, size = descr[0], descr[1], descr[2:]
    if kind in 'iufcb':
        words = f'{KINDS[kind]}{int(size) * 8}' if kind != 'b' else 'bool'
    elif kind == 'U':
        words = f'unicode string of {size} characters'
    elif kind in 'Mm':
        words = f'{KINDS[kind]}{size}'
    else:
        words = KINDS.get(kind, descr) + (f' ({size} bytes)' if size and kind != 'O' else '')
    return f"{words}, {ORDERS.get(order, order)}" if order in '<>' else words


def _itemsize(descr):
    if isinstance(descr, list):
        return sum(_itemsize(field[1]) * prod(field[2] if len(field) > 2 else ()) for field in descr)
    kind, size = descr[1], descr[2:]
    digits = ''.join(ch for ch in size if ch.isdigit())
    return int(digits or 0) * (4 if kind == 'U' else 1) if kind not in 'Mm' else 8


def _rows(header, version, data_bytes=None):
    descr, shape = header['descr'], tuple(header['shape'])
    count = prod(shape)
    rows = [
        ('dtype', _dtype(descr)),
        ('Shape', f"{' × '.join(map(str, shape)) or 'scalar'} ({count:,} elements)"),
        ('Order', 'Fortran (column-major)' if header.get('fortran_order') else 'C (row-major)'),
        ('Data', f'{count * _itemsize(descr):,} bytes' if 'O' not in str(descr) else 'pickled objects (size unknown)'),
        ('Format', f'.npy {version}'),
    ]
    if 'O' in str(descr):
        rows.append(('Loading', 'needs allow_pickle=True: unpickling runs code from the file; only for trusted files'))
    if data_bytes is not None:
        rows.append(('Stored', f'{data_bytes:,} bytes after the header'))
    return rows


def file_info(file, api):
    if file.path.endswith('.npz'):
        if not zipfile.is_zipfile(file.absolute):
            return Section('NumPy', [('Read', 'not a zip: not an .npz')])
        sections = []
        with zipfile.ZipFile(file.absolute) as archive:
            members = [info for info in archive.infolist() if info.filename.endswith('.npy')]
            for info in members[:50]:
                with archive.open(info) as stream:
                    found = _header(stream)
                name = info.filename.removesuffix('.npy')
                sections.append(Section(f'Array {name}', _rows(*found[:2]) if found else [('Read', 'not an .npy header')]))
        summary = Section('NumPy archive (.npz)', [('Arrays', f"{len(members)}{' (first 50 shown)' if len(members) > 50 else ''}"), ('Compressed', 'yes' if any(i.compress_type for i in members) else 'no')])
        return [summary, *sections]
    with file.absolute.open('rb') as stream:
        found = _header(stream)
    if not found:
        return Section('NumPy', [('Read', 'no .npy header')])
    header, version, offset = found
    return Section('NumPy array (.npy)', _rows(header, version, file.absolute.stat().st_size - offset))
