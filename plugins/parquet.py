"""Parquet: a file's metadata from its footer, and its first rows as a table — all with the standard library
(no pyarrow; data pages are decoded here).

The Info view: rows, row groups, the creating library, the schema (every column with its physical and logical type
and whether it may be null, nested lists and maps included), compression per column, sizes on disk and unpacked,
and the keys of the key/value metadata (their values, often whole schemas, are left out). Column statistics are
not shown: their min/max are values from the data.
The table hook (a tab's data view, GET /api/table): the first `limit` rows (default 200) of the flat columns as
{columns, rows, total, note}. Data pages v1 and v2 are decoded; PLAIN and dictionary encoding, RLE/bit-packed
levels, and the none, snappy, gzip and (on Python 3.14+) zstd codecs; lzo, brotli and lz4 are not.
Nested (repeated) columns are listed in the note, not shown.
The footer and the pages are Thrift's compact protocol, decoded generically, then read by the Parquet field numbers.
Settings: max_footer_bytes (default 64000000).
"""

import struct
import zlib
from datetime import datetime, timezone

try:  # Python 3.14's standard library has zstd (PEP 784); older Pythons do not
    from compression import zstd as _zstd
except ImportError:
    _zstd = None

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


# Data pages: the first rows as a table.

PAGE_DATA, PAGE_DICTIONARY, PAGE_DATA_V2 = 0, 2, 3
ENC_PLAIN, ENC_PLAIN_DICTIONARY, ENC_RLE_DICTIONARY = 0, 2, 8


def _snappy(data):
    """Snappy raw format: a varint length preamble, then literal and copy elements."""
    _, position = _varint(data, 0)  # the uncompressed length; the elements carry the data
    out = bytearray()
    while position < len(data):
        tag = data[position]
        position += 1
        kind = tag & 3
        if kind == 0:
            size = tag >> 2
            if size < 60:
                length = size + 1
            else:
                extra = size - 59
                length = int.from_bytes(data[position:position + extra], 'little') + 1
                position += extra
            out += data[position:position + length]
            position += length
        else:
            if kind == 1:
                length, offset = ((tag >> 2) & 7) + 4, ((tag >> 5) << 8) | data[position]
                position += 1
            elif kind == 2:
                length, offset = (tag >> 2) + 1, int.from_bytes(data[position:position + 2], 'little')
                position += 2
            else:
                length, offset = (tag >> 2) + 1, int.from_bytes(data[position:position + 4], 'little')
                position += 4
            for _ in range(length):
                out.append(out[-offset])
    return bytes(out)


def _decompress(codec, data):
    if codec == 0:
        return data
    if codec == 1:
        return _snappy(data)
    if codec == 2:
        return zlib.decompress(data, 16 + zlib.MAX_WBITS)
    if codec == 6 and _zstd is not None:
        return _zstd.decompress(data)
    raise ValueError(f'{CODECS.get(codec, codec)} compression is not supported by the built-in reader '
                     '(none, snappy, gzip' + (', zstd' if _zstd else '') + ')')


def _bits(level):
    return max(1, level.bit_length())


def _hybrid(data, position, bit_width, count):
    """The RLE/bit-packed hybrid (levels, dictionary indices): `count` values from data at position."""
    values, mask = [], (1 << bit_width) - 1
    while len(values) < count and position < len(data):
        header, position = _varint(data, position)
        if header & 1:  # bit-packed run: header >> 1 groups of 8 values, LSB first
            acc = bits = 0
            for _ in range((header >> 1) * 8):
                while bits < bit_width:
                    acc |= data[position] << bits
                    position += 1
                    bits += 8
                values.append(acc & mask)
                acc >>= bit_width
                bits -= bit_width
        else:  # RLE run: header >> 1 copies of one value
            size = (bit_width + 7) // 8
            value = int.from_bytes(data[position:position + size], 'little')
            position += size
            values.extend([value] * (header >> 1))
    return values[:count], position


def _plain(data, position, physical, type_length, count):
    """PLAIN-encoded values of one physical type."""
    if physical == 0:  # BOOLEAN: bit-packed, LSB first
        values = [bool((data[position + (index >> 3)] >> (index & 7)) & 1) for index in range(count)]
        return values, position + ((count + 7) >> 3)
    if physical == 1:
        return list(struct.unpack_from(f'<{count}i', data, position)), position + 4 * count
    if physical == 2:
        return list(struct.unpack_from(f'<{count}q', data, position)), position + 8 * count
    if physical == 3:  # INT96: nanoseconds of the day, then the Julian day
        values = [data[position + 12 * index:position + 12 * index + 12] for index in range(count)]
        return values, position + 12 * count
    if physical == 4:
        return list(struct.unpack_from(f'<{count}f', data, position)), position + 4 * count
    if physical == 5:
        return list(struct.unpack_from(f'<{count}d', data, position)), position + 8 * count
    if physical == 6:  # BYTE_ARRAY: a length, then the bytes
        values = []
        for _ in range(count):
            length = struct.unpack_from('<I', data, position)[0]
            position += 4
            values.append(data[position:position + length])
            position += length
        return values, position
    if physical == 7:  # FIXED_LEN_BYTE_ARRAY
        values = [data[position + type_length * index:position + type_length * (index + 1)] for index in range(count)]
        return values, position + type_length * count
    raise ValueError(f'physical type {physical}')


def _leaves(schema):
    """Every leaf column as (path, element, max_definition, max_repetition, nested); nested when a repeated
    ancestor makes it a list — those are not shown in the table."""
    leaves, index = [], 1

    def walk(prefix, count, definition, repetition, nested):
        nonlocal index
        for _ in range(count):
            element = schema[index]
            index += 1
            name = _text(element.get(4, b'?'))
            path = f'{prefix}.{name}' if prefix else name
            kind = element.get(3, 0)
            child_def = definition + (kind in (1, 2))
            child_rep = repetition + (kind == 2)
            if element.get(5):
                walk(path, element[5], child_def, child_rep, nested or kind == 2)
            else:
                leaves.append((path, element, child_def, child_rep, nested or kind == 2))

    walk('', schema[0].get(5, len(schema) - 1), 0, 0, False)
    return leaves


def _read_column(stream, meta, element, max_def, stop_after):
    """One column chunk's values as (definition level, value) pairs, stopping after `stop_after` rows' worth.
    Only flat columns (no repetition levels) are read."""
    physical = meta.get(1, 6)
    codec = meta.get(4, 0)
    type_length = element.get(7, 0)
    path = '.'.join(_text(part) for part in meta.get(3, []))
    start = meta.get(11) or meta.get(9)  # dictionary page, else first data page
    if not start:
        raise ValueError(f'column {path}: no page offset in the footer')
    stream.seek(start)
    blob = stream.read(meta.get(7) or meta.get(6) or 0)
    dictionary, pairs, position, collected = [], [], 0, 0
    def_bits = _bits(max_def)
    while position < len(blob) and collected < stop_after:
        header, position = _struct(blob, position)
        page = blob[position:position + header.get(3, 0)]
        position += header.get(3, 0)
        kind = header.get(1)
        if kind == PAGE_DICTIONARY:
            dictionary, _ = _plain(_decompress(codec, page), 0, physical, type_length, header.get(7, {}).get(1, 0))
            continue
        if kind == PAGE_DATA:
            info = header.get(5, {})
            count, encoding, at = info.get(1, 0), info.get(2, ENC_PLAIN), 0
            raw = _decompress(codec, page)
            if max_def:
                length = struct.unpack_from('<I', raw, at)[0]
                levels, at = _hybrid(raw, at + 4, def_bits, count)
            else:
                levels = [0] * count
            present = sum(1 for level in levels if level == max_def)
            page_values = _values(raw, at, encoding, physical, type_length, present, dictionary, path)
            values = iter(page_values)
            pairs.extend((level, next(values) if level == max_def else None) for level in levels)
            collected += count
        elif kind == PAGE_DATA_V2:
            info = header.get(8, {})
            count, encoding = info.get(1, 0), info.get(4, ENC_PLAIN)
            def_bytes = info.get(5, 0)
            levels = _hybrid(page, def_bytes, def_bits, count)[0] if max_def else [0] * count
            present = sum(1 for level in levels if level == max_def)
            body = page[def_bytes + info.get(6, 0):]
            if info.get(7, True):
                body = _decompress(codec, body)
            page_values = _values(body, 0, encoding, physical, type_length, present, dictionary, path)
            values = iter(page_values)
            pairs.extend((level, next(values) if level == max_def else None) for level in levels)
            collected += count
    return pairs


def _values(data, position, encoding, physical, type_length, count, dictionary, path):
    if encoding in (ENC_PLAIN_DICTIONARY, ENC_RLE_DICTIONARY):
        indices, _ = _hybrid(data, position + 1, data[position], count)
        return [dictionary[index] if index < len(dictionary) else None for index in indices]
    if encoding == ENC_PLAIN:
        values, _ = _plain(data, position, physical, type_length, count)
        return values
    raise ValueError(f'column {path}: encoding {encoding} is not supported by the built-in reader (PLAIN, dictionary)')


def _cell(value, element):
    """A decoded value as the table shows it: timestamps and dates as text, decimals scaled, bytes as UTF-8 or hex."""
    if value is None:
        return None
    physical = element.get(1, 6)
    if physical == 3:  # INT96 -> an ISO timestamp (UTC)
        nanos = int.from_bytes(value[:8], 'little', signed=True)
        day = int.from_bytes(value[8:12], 'little', signed=True)
        return _moment((day - 2440588) * 86400 + nanos / 1e9)
    logical = element.get(10)
    if isinstance(logical, dict) and logical and isinstance(value, int):
        kind, detail = next(iter(logical.items()))
        if kind == 8 and isinstance(detail, dict):  # TIMESTAMP: unit ms, µs or ns
            unit = next(iter(detail.get(2, {}) or {3: None}), 3)
            return _moment(value / {1: 1e3, 2: 1e6, 3: 1e9}.get(unit, 1e9))
        if kind == 6:  # DATE: days since the epoch
            return datetime.fromtimestamp(value * 86400, tz=timezone.utc).strftime('%Y-%m-%d')
        if kind == 7 and isinstance(detail, dict):  # TIME
            unit = next(iter(detail.get(2, {}) or {3: None}), 3)
            seconds = value / {1: 1e3, 2: 1e6, 3: 1e9}.get(unit, 1e9)
            return datetime.fromtimestamp(seconds, tz=timezone.utc).strftime('%H:%M:%S.%f')[:-3]
        if kind == 5 and isinstance(detail, dict):  # DECIMAL
            scale = detail.get(1, 0)
            return f'{value / 10 ** scale:.{scale}f}' if scale else value
    if isinstance(value, bytes):
        try:
            return value.decode('utf-8')
        except UnicodeDecodeError:
            return '0x' + value.hex()
    return value


def _moment(seconds):
    return datetime.fromtimestamp(seconds, tz=timezone.utc).strftime('%Y-%m-%d %H:%M:%S.%f')[:-3] + 'Z'


def table(file, limit, api):
    """The file's first `limit` rows as a table, for a tab's data view: {columns, rows, total, note}."""
    with file.absolute.open('rb') as stream:
        if stream.read(4) != b'PAR1':
            raise ValueError('not a Parquet file (no PAR1 magic)')
        stream.seek(-8, 2)
        length, magic = struct.unpack('<I4s', stream.read(8))
        if magic != b'PAR1' or length > min(file.absolute.stat().st_size - 12, api.settings.get('max_footer_bytes', 64_000_000)):
            raise ValueError('encrypted footer, or a truncated file')
        stream.seek(-8 - length, 2)
        meta, _ = _struct(stream.read(length), 0)
        leaves = _leaves(meta.get(2, []))
        flat = [leaf for leaf in leaves if not leaf[4]]
        skipped = [leaf[0] for leaf in leaves if leaf[4]]
        total, rows, remaining = meta.get(3, 0), [], limit
        failures = []
        for group in meta.get(4, []):
            if remaining <= 0:
                break
            take = min(remaining, group.get(3, 0))
            remaining -= take
            # each row group has its own column chunks (their own page offsets)
            chunks = {'.'.join(_text(part) for part in chunk.get(3, {}).get(3, [])): chunk.get(3, {})
                      for chunk in group.get(1, [])}
            columns_values = {}
            for path, element, max_def, _, _ in flat:
                chunk_meta = chunks.get(path)
                if chunk_meta is None:
                    continue
                try:
                    columns_values[path] = (element, _read_column(stream, chunk_meta, element, max_def, take))
                except ValueError as error:
                    failures.append(str(error))
            for index in range(take):
                rows.append([_cell(pairs[index][1], element) if index < len(pairs) else None
                             for element, pairs in columns_values.values()])
        columns = [{'name': path, 'type': _type(element)} for path, element, _, _, _ in flat if path in columns_values]
        note = []
        if skipped:
            note.append(f'nested columns not shown: {", ".join(skipped)}')
        if failures:
            note.append('; '.join(dict.fromkeys(failures)))
        if len(rows) < total:
            note.append(f'first {len(rows):,} of {total:,} rows')
        return {'columns': columns, 'rows': rows, 'total': total, 'note': '; '.join(note)}
