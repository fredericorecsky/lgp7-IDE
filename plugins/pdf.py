"""PDF: what a PDF says about itself, through poppler's pdfinfo when installed; else the standard library reads the
version, whether it is encrypted, and an approximate page count. Author fields are left out: they name people.
Settings: binary (default "pdfinfo").
"""

import re

from editor.plugin_api import Section

EXTENSIONS = {'pdf'}
# pdfinfo's fields shown, in its own words; Author is not one of them.
SHOWN = (
    'Title', 'Subject', 'Keywords', 'Creator', 'Producer', 'CreationDate', 'ModDate', 'Pages', 'Encrypted',
    'Page size', 'Page rot', 'Tagged', 'Form', 'JavaScript', 'Optimized', 'PDF version',
)


def file_info(file, api):
    pdfinfo = api.which(api.settings.get('binary', 'pdfinfo'))
    if pdfinfo:
        result = api.run([pdfinfo, '-isodates', str(file.absolute)], timeout=10)
        if result.returncode == 0:
            fields = dict(line.split(':', 1) for line in result.stdout.splitlines() if ':' in line)
            rows = [(key, fields[key].strip()) for key in SHOWN if fields.get(key, '').strip()]
            return Section('PDF', rows + [('Read with', 'pdfinfo')])
    data = file.absolute.read_bytes()
    version = re.match(rb'%PDF-(\d\.\d)', data)
    rows = [
        ('PDF version', version.group(1).decode() if version else 'unknown'),
        ('Pages (approximate)', str(len(re.findall(rb'/Type\s*/Page[^s]', data)))),
        ('Encrypted', 'yes' if b'/Encrypt' in data else 'no'),
        ('Read with', 'the standard library (pdfinfo not found)'),
    ]
    return Section('PDF', rows)
