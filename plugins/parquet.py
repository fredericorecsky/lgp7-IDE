"""Parquet: a file's metadata, read from its footer with the standard library (no pyarrow; no data page is read).

Rows, row groups, the creating library, the schema (every column with its physical and logical type and whether it
may be null, nested lists and maps included), compression per column, sizes on disk and unpacked, and the keys
of the key/value metadata (their values, often whole schemas, are left out). Column statistics are not shown: their
min/max are values from the data.
The footer is Thrift's compact protocol, decoded here generically, then read by the Parquet field numbers.
Settings: max_footer_bytes (default 64000000).
"""

import struct

from editor.plugin_api import Section

EXTENSIONS = {'parquet', 'parq', 'pq'}
PHYSICAL = {0: 'BOOLEAN', 1: 'INT32', 2: 'INT64', 3: 'INT96', 4: 'FLOAT', 5: 'DOUBLE', 6: 'BYTE_ARRAY', 7: 'FIXED_LEN_BYTE_ARRAY'}
REPETITION = {0: 'required', 1: 'optional', 2: 'repeated'}
CODECS = {0: 'none', 1: 'snappy', 2: 'gzip', 3: 'lzo', 4: 'brotli', 5: 'lz4', 6: 'zstd', 7: 'lz4 raw'}
CONVERTED = {0: 'UTF8', 1: 'MAP', 2: 'MAP_KEY_VALUE', 3: 'LIST', 4: 'ENUM', 5: 'DECIMAL', 6: 'DATE', 7: 'TIME_MILLIS',
             8: 'TIME_MICROS', 9: 'TIMESTAMP_MILLIS', 10: 'TIMESTAMP_MICROS', 17: 'UINT_64', 18: 'INT_8', 21: 'INT_64', 19: 'JSON'}
LOGICAL = {1: 'STRING', 2: 'MAP', 3: 'LIST', 4: 'ENUM', 5: 'DECIMAL', 6: 'DATE', 7: 'TIME', 8: 'TIMESTAMP', 10: 'INTEGER',
           11: 'NULL', 12: 'JSON', 13: 'BSON', 14: 'UUID', 15: 'FLOAT16', 16: 'VARIANT', 17: 'GEOMETRY', 18: 'GEOGRAPHY'}
UNITS = {1: 'ms', 2: 'µs', 3: 'ns'}


# Thrift compact protocol, generic: a struct is {field id: value}, a list a list.

def _varint(data, position):
    value = shift = 0
    while True:
        byte = data[position]
        position += 1
        value |= (byte & 0x7F) << shift
        shift += 7
        if not byte & 0x80:
            return value, position


def _zigzag(value):
    return (value >> 1) ^ -(value & 1)


def _value(data, position, kind):
    if kind in (1, 2):
        return kind == 1, position
    if kind == 3:
        return struct.unpack('b', data[position:position + 1])[0], position + 1
    if kind in (4, 5, 6):
        value, position = _varint(data, position)
        return _zigzag(value), position
    if kind == 7:
        return struct.unpack('<d', data[position:position + 8])[0], position + 8
    if kind == 8:
        length, position = _varint(data, position)
        return data[position:position + length], position + length
    if kind in (9, 10):
        header = data[position]
        position += 1
        size, element = header >> 4, header & 0x0F
        if size == 15:
            size, position = _varint(data, position)
        items = []
        for _ in range(size):
            if element in (1, 2):
                items.append(data[position] == 1)
                position += 1
            else:
                item, position = _value(data, position, element)
                items.append(item)
        return items, position
    if kind == 11:
        size, position = _varint(data, position)
        if not size:
            return {}, position
        types = data[position]
        position += 1
        pairs = {}
        for _ in range(size):
            key, position = _value(data, position, types >> 4)
            pairs[key], position = _value(data, position, types & 0x0F)
        return pairs, position
    if kind == 12:
        return _struct(data, position)
    raise ValueError(f'thrift type {kind}')


def _struct(data, position):
    fields, last = {}, 0
    while True:
        header = data[position]
        position += 1
        if header == 0:
            return fields, position
        delta, kind = header >> 4, header & 0x0F
        if delta:
            field = last + delta
        else:
            raw, position = _varint(data, position)
            field = _zigzag(raw)
        fields[field], position = _value(data, position, kind)
        last = field


# Parquet

def _text(value):
    return value.decode('utf-8', 'replace') if isinstance(value, bytes) else str(value)


def _type(element):
    physical = PHYSICAL.get(element.get(1), '')
    logical = element.get(10)
    if isinstance(logical, dict) and logical:
        kind, detail = next(iter(logical.items()))
        name = LOGICAL.get(kind, f'logical {kind}')
        if kind == 8 and isinstance(detail, dict):
            unit = next(iter(detail.get(2, {}) or {}), None)
            name += f" ({UNITS.get(unit, '?')}{', UTC' if detail.get(1) else ''})"
        elif kind == 10 and isinstance(detail, dict):
            name = f"{'' if detail.get(2) else 'U'}INT{detail.get(1)}"
        elif kind == 5:
            name += f'({element.get(8)}, {element.get(7)})'
        return f'{name} ({physical})' if physical else name
    if 6 in element:
        return f'{CONVERTED.get(element[6], element[6])} ({physical})' if physical else CONVERTED.get(element[6], str(element[6]))
    return physical or 'group'


def _columns(schema):
    """Each schema element below the root as (path, type, repetition), groups included, in order."""
    rows, index = [], 1

    def walk(prefix, count):
        nonlocal index
        for _ in range(count):
            element = schema[index]
            index += 1
            name = _text(element.get(4, b'?'))
            path = f'{prefix}.{name}' if prefix else name
            rows.append((path, _type(element), REPETITION.get(element.get(3), 'required')))
            if element.get(5):
                walk(path, element[5])

    walk('', schema[0].get(5, len(schema) - 1))
    return rows


def _size(size):
    for unit in ('bytes', 'KiB', 'MiB', 'GiB', 'TiB'):
        if size < 1024 or unit == 'TiB':
            return f'{size:.0f} {unit}' if unit == 'bytes' else f'{size:.1f} {unit}'
        size /= 1024
    return ''


def file_info(file, api):
    size = file.absolute.stat().st_size
    with file.absolute.open('rb') as stream:
        if stream.read(4) != b'PAR1' or size < 12:
            return Section('Parquet', [('Read', 'not a Parquet file (no PAR1 magic)')])
        stream.seek(-8, 2)
        length, magic = struct.unpack('<I4s', stream.read(8))
        if magic != b'PAR1':
            return Section('Parquet', [('Read', 'encrypted footer (PARE) or a truncated file')])
        if length > min(size - 12, api.settings.get('max_footer_bytes', 64_000_000)):
            return Section('Parquet', [('Read', f'footer of {length} bytes: not read')])
        stream.seek(-8 - length, 2)
        meta, _ = _struct(stream.read(length), 0)
    groups = meta.get(4, [])
    chunks = [chunk.get(3, {}) for group in groups for chunk in group.get(1, [])]
    codecs = sorted({CODECS.get(chunk.get(4), str(chunk.get(4))) for chunk in chunks})
    packed = sum(chunk.get(7, 0) for chunk in chunks)
    unpacked = sum(chunk.get(6, 0) for chunk in chunks)
    columns = _columns(meta.get(2, [{}]))
    leaves = sum(1 for path, kind, _ in columns if kind != 'group' and not any(other.startswith(path + '.') for other, *_ in columns))
    rows = [
        ('Rows', f'{meta.get(3, 0):,}'),
        ('Row groups', f"{len(groups)} (rows per group: {', '.join(f'{g.get(3, 0):,}' for g in groups[:8])}{' …' if len(groups) > 8 else ''})"),
        ('Columns', f'{leaves} leaf columns, {len(columns)} schema fields'),
        ('Compression', ', '.join(codecs) or '—'),
        ('Size', f'{_size(packed)} on disk, {_size(unpacked)} unpacked' + (f' ({packed / unpacked:.0%})' if unpacked else '')),
        ('Created by', _text(meta.get(6, b'?'))),
        ('Format version', str(meta.get(1, '?'))),
    ]
    keys = [_text(pair.get(1, b'')) for pair in meta.get(5, [])]
    if keys:
        rows.append(('Metadata keys', ', '.join(keys)))
    return [Section('Parquet', rows), Section('Schema', [(path, f'{kind} · {repetition}') for path, kind, repetition in columns])]
