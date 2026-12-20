"""Archives: what a zip or tar holds, in the Info view, without extracting anything.

Zip family (zip, jar, war, whl, apk, epub, nupkg): read from its central directory only: entries, sizes and the
compression ratio, dates, encrypted entries, the archive comment, the largest entries, top-level folders; for a
wheel its METADATA name and version, for a jar its manifest (both tiny members, read only when small). Tar (plain or
gz, bz2, xz): its member list (compressed tars are decompressed as a stream to list them, up to max_bytes). A plain
.gz: the name and size its header records. Entries that would land outside the folder they are extracted into
(absolute paths, `..`) are flagged.
Settings: max_bytes (default 500000000), the largest tar listed.
"""

import tarfile
import zipfile
from datetime import datetime

from editor.plugin_api import Section

EXTENSIONS = {'zip', 'jar', 'war', 'ear', 'whl', 'apk', 'epub', 'nupkg', 'tar', 'tgz', 'gz', 'tbz2', 'bz2', 'txz', 'xz'}
SMALL = 64 * 1024
COMPRESSION = (('.tar.gz', 'gzip'), ('.tgz', 'gzip'), ('.tar.bz2', 'bzip2'), ('.tbz2', 'bzip2'), ('.tar.xz', 'xz'), ('.txz', 'xz'))


def _size(size):
    for unit in ('bytes', 'KiB', 'MiB', 'GiB'):
        if size < 1024 or unit == 'GiB':
            return f'{size:.0f} {unit}' if unit == 'bytes' else f'{size:.1f} {unit}'
        size /= 1024
    return ''


def _unsafe(name):
    return name.startswith('/') or '..' in name.replace('\\', '/').split('/')


def file_info(file, api):
    path = file.absolute
    if zipfile.is_zipfile(path):
        return _zip(path)
    if path.stat().st_size <= api.settings.get('max_bytes', 500_000_000):
        try:
            with tarfile.open(path, 'r:*') as archive:
                return _tar(archive, path)
        except (tarfile.TarError, OSError, EOFError):
            pass
    if path.name.endswith('.gz'):
        return _gzip(path)
    return Section('Archive', [('Read', 'not a zip or tar this plugin can read')])


def _zip(path):
    with zipfile.ZipFile(path) as archive:
        entries = archive.infolist()
        files = [entry for entry in entries if not entry.is_dir()]
        total = sum(entry.file_size for entry in files)
        packed = sum(entry.compress_size for entry in files)
        dates = sorted(datetime(*entry.date_time) for entry in files) if files else []
        rows = [
            ('Format', f"zip{' (zip64)' if any(entry.file_size >= 0xFFFFFFFF for entry in entries) else ''}"),
            ('Entries', f'{len(files)} files, {len(entries) - len(files)} folders'),
            ('Size', f'{_size(total)} unpacked, {_size(packed)} packed' + (f' ({packed / total:.0%})' if total else '')),
        ]
        if dates:
            rows.append(('Dates', f'{dates[0]:%Y-%m-%d} to {dates[-1]:%Y-%m-%d}'))
        encrypted = sum(entry.flag_bits & 1 for entry in files)
        if encrypted:
            rows.append(('Encrypted entries', str(encrypted)))
        unsafe = [entry.filename for entry in entries if _unsafe(entry.filename)]
        if unsafe:
            rows.append(('Unsafe paths', f"{len(unsafe)} (would land outside the folder): {', '.join(unsafe[:5])}"))
        if archive.comment:
            rows.append(('Comment', archive.comment.decode('utf-8', 'replace')[:300]))
        tops = sorted({entry.filename.split('/', 1)[0] for entry in entries})
        rows.append(('Top level', ', '.join(tops[:20]) + (f' … ({len(tops)})' if len(tops) > 20 else '')))
        sections = [Section('Zip', rows)]
        sections += _package(archive, path)
        largest = sorted(files, key=lambda entry: -entry.file_size)[:10]
        sections.append(Section('Largest entries', [(entry.filename, f'{_size(entry.file_size)} · {datetime(*entry.date_time):%Y-%m-%d}') for entry in largest]))
    return sections


def _member(archive, name):
    """A small member's text, or None (absent, or too big to read)."""
    try:
        info = archive.getinfo(name)
    except KeyError:
        return None
    return archive.read(info).decode('utf-8', 'replace') if info.file_size <= SMALL else None


def _package(archive, path):
    """What a wheel's METADATA or a jar's manifest says (small members only)."""
    names = archive.namelist()
    if path.suffix == '.whl':
        metadata = next((name for name in names if name.endswith('.dist-info/METADATA')), None)
        text = _member(archive, metadata) if metadata else None
        if text:
            fields = dict(line.split(': ', 1) for line in text.split('\n\n', 1)[0].splitlines() if ': ' in line and not line.startswith(' '))
            keys = ('Name', 'Version', 'Summary', 'Requires-Python', 'License-Expression', 'License')
            return [Section('Wheel', [(key, fields[key][:200]) for key in keys if fields.get(key)])]
    manifest = _member(archive, 'META-INF/MANIFEST.MF')
    if manifest:
        fields = dict(line.split(': ', 1) for line in manifest.splitlines() if ': ' in line)
        keys = ('Main-Class', 'Implementation-Title', 'Implementation-Version', 'Created-By', 'Build-Jdk-Spec')
        rows = [(key, fields[key].strip()) for key in keys if fields.get(key)]
        if rows:
            return [Section('Manifest', rows)]
    return []


def _tar(archive, path):
    members = archive.getmembers()
    files = [member for member in members if member.isfile()]
    links = [member for member in members if member.issym() or member.islnk()]
    total = sum(member.size for member in files)
    dates = sorted(member.mtime for member in files)
    rows = [
        ('Format', 'tar' + next((f' ({kind})' for ending, kind in COMPRESSION if path.name.endswith(ending)), '')),
        ('Entries', f'{len(files)} files, {sum(member.isdir() for member in members)} folders, {len(links)} links'),
        ('Size', f'{_size(total)} unpacked'),
    ]
    if dates:
        rows.append(('Dates', f'{datetime.fromtimestamp(dates[0]):%Y-%m-%d} to {datetime.fromtimestamp(dates[-1]):%Y-%m-%d}'))
    unsafe = [member.name for member in members if _unsafe(member.name) or (member.issym() and _unsafe(member.linkname))]
    if unsafe:
        rows.append(('Unsafe paths', f"{len(unsafe)} (would land outside the folder): {', '.join(unsafe[:5])}"))
    tops = sorted({member.name.lstrip('./').split('/', 1)[0] for member in members if member.name.lstrip('./')})
    rows.append(('Top level', ', '.join(tops[:20]) + (f' … ({len(tops)})' if len(tops) > 20 else '')))
    largest = sorted(files, key=lambda member: -member.size)[:10]
    return [Section('Tar', rows), Section('Largest entries', [(member.name, _size(member.size)) for member in largest])]


def _gzip(path):
    with path.open('rb') as stream:
        header = stream.read(10)
        name = b''
        if len(header) == 10 and header[3] & 0x08:
            if header[3] & 0x04:
                extra = int.from_bytes(stream.read(2), 'little')
                stream.read(extra)
            while (byte := stream.read(1)) not in (b'\0', b''):
                name += byte
        stream.seek(-4, 2)
        size = int.from_bytes(stream.read(4), 'little')
    rows = [('Format', 'gzip (one file)'), ('Original name', name.decode('latin-1') or '—'),
            ('Unpacked size', f'{_size(size)} (modulo 4 GiB, as gzip records it)'),
            ('Modified', datetime.fromtimestamp(int.from_bytes(header[4:8], 'little')).strftime('%Y-%m-%d %H:%M') if len(header) >= 8 and any(header[4:8]) else '—')]
    return Section('Gzip', rows)
