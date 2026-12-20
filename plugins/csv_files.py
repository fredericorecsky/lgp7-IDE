"""CSV and TSV: the table's shape in the Info view, read with the standard library.

Delimiter and quoting as sniffed, whether the first row is a header (and its column names), rows and columns,
rows whose column count differs from the header's, empty cells. Files over max_bytes are counted on their first
max_bytes only, and say so.
Settings: max_bytes (default 50000000).
"""

import csv
import io

from editor.plugin_api import Section

EXTENSIONS = {'csv', 'tsv'}


def file_info(file, api):
    limit = api.settings.get('max_bytes', 50_000_000)
    with file.absolute.open('rb') as stream:
        raw = stream.read(limit)
        truncated = bool(stream.read(1))
    text = raw.decode('utf-8-sig', 'replace')
    sample = text[:64_000]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=',;\t|')
        has_header = csv.Sniffer().has_header(sample)
    except csv.Error:
        dialect, has_header = (csv.excel_tab if file.path.endswith('.tsv') else csv.excel), True
    rows = list(csv.reader(io.StringIO(text), dialect))
    if truncated and rows:
        rows.pop()
    if not rows:
        return Section('CSV', [('Rows', '0')])
    width = len(rows[0])
    body = rows[1:] if has_header else rows
    uneven = [index for index, row in enumerate(rows, 1) if len(row) != width]
    empty = sum(1 for row in body for cell in row if not cell.strip())
    names = {'\t': 'tab', ',': 'comma', ';': 'semicolon', '|': 'pipe'}
    summary = [
        ('Delimiter', names.get(dialect.delimiter, repr(dialect.delimiter))),
        ('Header', 'yes' if has_header else 'no (guessed)'),
        ('Rows', f"{len(body):,} data rows{' (first ' + str(limit) + ' bytes only)' if truncated else ''}"),
        ('Columns', str(width)),
        ('Uneven rows', f"{len(uneven)}{': rows ' + ', '.join(map(str, uneven[:10])) if uneven else ''}"),
        ('Empty cells', f'{empty:,}'),
    ]
    sections = [Section('CSV', summary)]
    if has_header:
        sections.append(Section('Columns', [(f'{index}', name) for index, name in enumerate(rows[0], 1)]))
    return sections
