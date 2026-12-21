"""Images: what PNG, GIF, JPEG, WebP and SVG files say about themselves, read with the standard library (nothing
is decoded).

PNG: size, depth, colour type, interlacing, resolution, animation, text chunks. WebP: size, lossy or lossless,
alpha, animation, EXIF/ICC present. GIF: version, size, colours,
frames, looping. JPEG: size, precision, components, progressive or not, JFIF density, and EXIF (camera, exposure,
dates, orientation, GPS position). EXIF Artist and Copyright are left out: they name people. SVG: width, height,
viewBox, the element counts, title and desc — parsed as XML, namespace-agnostic.
Settings: max_bytes (default 50000000), the largest file read.
"""

import struct
import xml.etree.ElementTree as ET

from editor.plugin_api import Section

EXTENSIONS = {'png', 'gif', 'jpg', 'jpeg', 'webp', 'svg'}

PNG_COLOUR = {0: 'grayscale', 2: 'RGB', 3: 'indexed', 4: 'grayscale and alpha', 6: 'RGB and alpha'}
ORIENTATION = {
    1: 'normal', 2: 'mirrored', 3: 'rotated 180°', 4: 'mirrored vertically', 5: 'mirrored, rotated 90° left',
    6: 'rotated 90° right', 7: 'mirrored, rotated 90° right', 8: 'rotated 90° left',
}
# EXIF tags shown, by IFD: tag -> label.
IFD0_TAGS = {0x010F: 'Camera make', 0x0110: 'Camera model', 0x0112: 'Orientation', 0x0131: 'Software', 0x0132: 'Modified'}
EXIF_TAGS = {
    0x9003: 'Taken', 0x829A: 'Exposure', 0x829D: 'Aperture', 0x8827: 'ISO', 0x920A: 'Focal length',
    0xA405: 'Focal length (35 mm)', 0xA434: 'Lens', 0x9209: 'Flash', 0xA002: 'Pixel width', 0xA003: 'Pixel height',
}
TYPE_SIZES = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 7: 1, 9: 4, 10: 8}


def file_info(file, api):
    data = file.absolute.read_bytes()[: api.settings.get('max_bytes', 50_000_000)]
    if data.startswith(b'\x89PNG\r\n\x1a\n'):
        return _png(data)
    if data[:6] in (b'GIF87a', b'GIF89a'):
        return _gif(data)
    if data.startswith(b'\xff\xd8'):
        return _jpeg(data)
    if data[:4] == b'RIFF' and data[8:12] == b'WEBP':
        return _webp(data)
    head = data.lstrip()[:4096]
    if head.startswith(b'<svg') or (head.startswith(b'<?xml') and b'<svg' in head):
        return _svg(data)
    return Section('Image', [('Format', 'not a PNG, GIF, JPEG, WebP or SVG, whatever the extension')])


def _local(tag):
    return tag.rsplit('}', 1)[-1]


def _svg(data):
    """An SVG's facts from its XML: size attributes, viewBox, element counts, title/desc. Malformed XML: one row."""
    try:
        root = ET.fromstring(data)
    except ET.ParseError as error:
        return Section('SVG image', [('XML', f'not well-formed: {error}')])
    if _local(root.tag) != 'svg':
        return Section('SVG image', [('Root element', _local(root.tag))])
    rows = []
    size = lambda value: value if value and value not in ('none',) else None  # noqa: E731
    width, height, viewBox = size(root.attrib.get('width')), size(root.attrib.get('height')), root.attrib.get('viewBox')
    if width and height:
        rows.append(('Size', f'{width} × {height}'))
    if viewBox:
        rows.append(('viewBox', viewBox))
    counts = {}
    title = desc = None
    for element in root.iter():
        name = _local(element.tag)
        counts[name] = counts.get(name, 0) + 1
        if name == 'title' and title is None and element.text:
            title = element.text.strip()
        if name == 'desc' and desc is None and element.text:
            desc = element.text.strip()
    shown = {name: count for name, count in sorted(counts.items(), key=lambda pair: -pair[1]) if name != 'svg'}
    rows.append(('Elements', f"{sum(shown.values())}: " + ', '.join(f'{count} {name}' for name, count in list(shown.items())[:12])))
    if title:
        rows.append(('Title', title[:200]))
    if desc:
        rows.append(('Description', desc[:200]))
    return Section('SVG image', rows)


def _webp(data):
    kind = data[12:16]
    rows = []
    if kind == b'VP8X' and len(data) >= 30:
        flags = data[20]
        width = int.from_bytes(data[24:27], 'little') + 1
        height = int.from_bytes(data[27:30], 'little') + 1
        rows = [('Size', f'{width} × {height} px'), ('Animated', 'yes' if flags & 0x02 else 'no'),
                ('Alpha', 'yes' if flags & 0x10 else 'no'), ('EXIF', 'yes' if flags & 0x08 else 'no'), ('ICC profile', 'yes' if flags & 0x20 else 'no')]
        rows.insert(1, ('Encoding', 'lossless' if b'VP8L' in data[30:4096] else 'lossy' if b'VP8 ' in data[30:4096] else 'extended'))
    elif kind == b'VP8 ' and len(data) >= 30:
        width, height = struct.unpack('<HH', data[26:30])
        rows = [('Size', f'{width & 0x3FFF} × {height & 0x3FFF} px'), ('Encoding', 'lossy'), ('Alpha', 'no'), ('Animated', 'no')]
    elif kind == b'VP8L' and len(data) >= 25:
        bits = int.from_bytes(data[21:25], 'little')
        rows = [('Size', f'{(bits & 0x3FFF) + 1} × {((bits >> 14) & 0x3FFF) + 1} px'), ('Encoding', 'lossless'),
                ('Alpha', 'yes' if bits >> 28 & 1 else 'no'), ('Animated', 'no')]
    return Section('WebP', rows or [('Read', f'unknown WebP chunk {kind!r}')])


def _png(data):
    rows, text = [], []
    position = 8
    frames = None
    while position + 8 <= len(data):
        length, kind = struct.unpack('>I4s', data[position:position + 8])
        body = data[position + 8:position + 8 + length]
        if kind == b'IHDR':
            width, height, depth, colour, _, _, interlace = struct.unpack('>IIBBBBB', body[:13])
            rows += [('Size', f'{width} × {height} px'), ('Bit depth', str(depth)),
                     ('Colour', PNG_COLOUR.get(colour, str(colour))), ('Interlaced', 'yes' if interlace else 'no')]
        elif kind == b'pHYs' and len(body) >= 9:
            x, y, unit = struct.unpack('>IIB', body[:9])
            rows.append(('Resolution', f'{round(x * 0.0254)} × {round(y * 0.0254)} dpi' if unit == 1 else f'{x}:{y} (aspect only)'))
        elif kind == b'acTL' and len(body) >= 4:
            frames = struct.unpack('>I', body[:4])[0]
        elif kind in (b'tEXt', b'iTXt'):
            keyword, _, value = body.partition(b'\0')
            if kind == b'iTXt':
                value = value[2:].split(b'\0', 2)[-1]
            text.append(f"{keyword.decode('latin-1')}: {value.decode('utf-8', 'replace')[:200]}")
        elif kind == b'IEND':
            break
        position += 12 + length
    rows.append(('Animated', f'yes, {frames} frames (APNG)' if frames else 'no'))
    return [Section('PNG', rows)] + ([Section('PNG text', text='\n'.join(text))] if text else [])


def _gif(data):
    width, height, packed = struct.unpack('<HHB', data[6:11])
    rows = [('Version', data[3:6].decode()), ('Size', f'{width} × {height} px')]
    if packed & 0x80:
        rows.append(('Global colours', str(2 ** ((packed & 7) + 1))))
    position = 13 + (3 * 2 ** ((packed & 7) + 1) if packed & 0x80 else 0)
    frames, loops = 0, None
    while position < len(data):
        block = data[position]
        if block == 0x2C:  # an image: descriptor, colour table, then LZW data in sub-blocks
            frames += 1
            local = data[position + 9]
            position += 10 + (3 * 2 ** ((local & 7) + 1) if local & 0x80 else 0) + 1
        elif block == 0x21:  # an extension: label, then sub-blocks
            if data[position + 1] == 0xFF and data[position + 3:position + 14] == b'NETSCAPE2.0':
                loops = struct.unpack('<H', data[position + 16:position + 18])[0]
            position += 2
        elif block == 0x3B:  # the trailer
            break
        else:
            break
        while position < len(data) and data[position]:
            position += data[position] + 1
        position += 1
    rows.append(('Frames', str(frames)))
    if frames > 1:
        rows.append(('Loops', 'forever' if loops == 0 else str(loops) if loops else 'once'))
    return Section('GIF', rows)


def _jpeg(data):
    rows, sections = [], []
    position = 2
    while position + 4 <= len(data) and data[position] == 0xFF:
        marker = data[position + 1]
        length = struct.unpack('>H', data[position + 2:position + 4])[0]
        body = data[position + 4:position + 2 + length]
        if marker == 0xE0 and body.startswith(b'JFIF\0') and len(body) >= 12:
            units, x, y = body[7], *struct.unpack('>HH', body[8:12])
            rows.append(('JFIF', f'version {body[5]}.{body[6]:02d}'))
            if units:
                rows.append(('Density', f"{x} × {y} {'dpi' if units == 1 else 'dots per cm'}"))
        elif marker == 0xE1 and body.startswith(b'Exif\0\0'):
            sections.append(Section('EXIF', _exif(body[6:]) or [('EXIF', 'present, nothing readable')]))
        elif 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            precision, height, width, components = struct.unpack('>BHHB', body[:6])
            rows[:0] = [('Size', f'{width} × {height} px'), ('Precision', f'{precision} bits'),
                        ('Components', {1: '1 (grayscale)', 3: '3 (colour)', 4: '4 (CMYK)'}.get(components, str(components))),
                        ('Progressive', 'yes' if marker in (0xC2, 0xC6, 0xCA, 0xCE) else 'no')]
        elif marker == 0xDA:  # start of scan: the headers are over
            break
        position += 2 + length
    return [Section('JPEG', rows)] + sections


def _exif(tiff):
    """The shown EXIF tags of a TIFF block: IFD0, its Exif IFD and its GPS IFD."""
    order = '<' if tiff[:2] == b'II' else '>'

    def ifd(offset):
        entries = {}
        if offset + 2 > len(tiff):
            return entries
        count = struct.unpack(order + 'H', tiff[offset:offset + 2])[0]
        for index in range(count):
            start = offset + 2 + 12 * index
            if start + 12 > len(tiff):
                break
            tag, kind, number = struct.unpack(order + 'HHI', tiff[start:start + 8])
            size = TYPE_SIZES.get(kind, 1) * number
            raw = tiff[start + 8:start + 12] if size <= 4 else tiff[struct.unpack(order + 'I', tiff[start + 8:start + 12])[0]:][:size]
            entries[tag] = _value(kind, number, raw, order)
        return entries

    rows = []
    first = ifd(struct.unpack(order + 'I', tiff[4:8])[0])
    for tag, label in IFD0_TAGS.items():
        if tag in first:
            value = ORIENTATION.get(first[tag], first[tag]) if tag == 0x0112 else first[tag]
            rows.append((label, str(value)))
    if 0x8769 in first:
        exif = ifd(first[0x8769])
        for tag, label in EXIF_TAGS.items():
            if tag in exif:
                rows.append((label, _shown(tag, exif[tag])))
    if 0x8825 in first:
        gps = ifd(first[0x8825])
        if 2 in gps and 4 in gps:
            latitude = _degrees(gps[2]) * (-1 if gps.get(1) == 'S' else 1)
            longitude = _degrees(gps[4]) * (-1 if gps.get(3) == 'W' else 1)
            rows.append(('GPS position', f'{latitude:.6f}, {longitude:.6f}'))
        if 6 in gps:
            rows.append(('GPS altitude', f'{gps[6]:.0f} m'))
    return rows


def _value(kind, number, raw, order):
    if kind == 2:
        return raw[:number].rstrip(b'\0').decode('utf-8', 'replace').strip()
    if kind in (5, 10):
        code = order + ('II' if kind == 5 else 'ii') * number
        parts = struct.unpack(code, raw[:8 * number])
        values = [top / bottom if bottom else 0 for top, bottom in zip(parts[::2], parts[1::2])]
        return values[0] if number == 1 else values
    if kind in (3, 4, 9):
        code = {3: 'H', 4: 'I', 9: 'i'}[kind]
        values = struct.unpack(order + code * number, raw[:TYPE_SIZES[kind] * number])
        return values[0] if number == 1 else values
    return raw


def _degrees(parts):
    degrees, minutes, seconds = (list(parts) + [0, 0, 0])[:3]
    return degrees + minutes / 60 + seconds / 3600


def _shown(tag, value):
    if tag == 0x829A:
        return f'1/{round(1 / value)} s' if value and value < 1 else f'{value:g} s'
    if tag == 0x829D:
        return f'f/{value:.1f}'
    if tag == 0x920A:
        return f'{value:.0f} mm'
    if tag == 0xA405:
        return f'{value} mm'
    if tag == 0x9209:
        return 'fired' if value & 1 else 'did not fire'
    return str(value)
