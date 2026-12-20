"""Certificates: everything OpenSSL can say about each PEM block of a file (or a DER file): certificates, requests
(CSR), PKCS #7 bundles (.p7b, .p7c, .p7s: the chain they carry, then each certificate), public keys, and of
private keys only what is public (algorithm, size, curve; never the key itself).

Per certificate: subject, issuer, serial, validity and days left, key algorithm, size and curve (brainpool and the
other named curves included), signature algorithm, every extension, SHA-256 fingerprint, and OpenSSL's full text.
A request also gets its self-signature verified. An encrypted private key is not opened.
Settings: binary (default "openssl"; OpenSSL 3 or later knows the most curves).
"""

import hashlib
import re
from datetime import datetime, timezone

from editor.plugin_api import Section

LANGUAGES = {'pem'}
EXTENSIONS = {'der', 'p7b', 'p7c', 'p7s', 'cert', 'modulus'}
BLOCK = re.compile(r'-----BEGIN ([A-Z0-9 ]+)-----.*?-----END \1-----', re.DOTALL)
CERTIFICATE = {'CERTIFICATE', 'TRUSTED CERTIFICATE', 'X509 CERTIFICATE'}
REQUEST = {'CERTIFICATE REQUEST', 'NEW CERTIFICATE REQUEST'}
PKCS7 = {'PKCS7', 'CMS'}
# Lines of `-text` worth a row of their own: label -> pattern.
KEY_FACTS = {
    'Key algorithm': r'Public Key Algorithm: (.+)',
    'Key size': r'Public-Key: \((.+?)\)',
    'Curve': r'ASN1 OID: (.+)',
    'NIST name': r'NIST CURVE: (.+)',
    'Signature algorithm': r'Signature Algorithm: (.+)',
}


def _openssl(api):
    return api.which(api.settings.get('binary', 'openssl'))


def file_info(file, api):
    data = file.absolute.read_bytes()
    text = data.decode('utf-8', 'replace')
    if file.path.endswith('.modulus'):
        return _modulus(file)
    if not _openssl(api):
        return Section('Certificate', [('Read', f"openssl not found ({api.settings.get('binary', 'openssl')})")])
    blocks = [(match.group(1), match.group(0)) for match in BLOCK.finditer(text)]
    if not blocks:
        return _der(file, api)
    sections = []
    for index, (label, pem) in enumerate(blocks, 1):
        title = f'{label.title()} {index} of {len(blocks)}' if len(blocks) > 1 else label.title()
        sections += _block(api, label, pem, title)
    return sections


def _run(api, *args, pem=None):
    result = api.run([_openssl(api), *args], input=pem, timeout=10)
    return result.returncode == 0, result.stdout + result.stderr


def _block(api, label, pem, title):
    if label in CERTIFICATE:
        return _certificate(api, title, pem=pem)
    if label in REQUEST:
        return _request(api, title, pem=pem)
    if label in PKCS7:
        return _pkcs7(api, pem=pem)
    if label.endswith('PUBLIC KEY'):
        ok, out = _run(api, 'pkey', '-pubin', '-noout', '-text_pub', pem=pem)
        return [Section(title, _facts(out) if ok else [('Read', 'OpenSSL could not read it')])]
    if label.endswith('PRIVATE KEY'):
        if 'ENCRYPTED' in label or 'Proc-Type: 4,ENCRYPTED' in pem:
            return [Section(title, [('Encrypted', 'yes: not opened')])]
        # -text_pub prints the public half only: the private key never leaves OpenSSL.
        ok, out = _run(api, 'pkey', '-noout', '-text_pub', '-passin', 'pass:', pem=pem)
        rows = _facts(out) if ok else [('Read', 'OpenSSL could not read it')]
        return [Section(title, [('Private key', 'present (only its public facts are shown)'), *rows])]
    return [Section(title, [('Block', f'{label}: not decoded here')])]


def _certificate(api, title, pem=None, der=None):
    source = ['-inform', 'DER', '-in', der] if der else []
    ok, out = _run(api, 'x509', *source, '-noout', '-subject', '-issuer', '-serial', '-startdate', '-enddate',
                   '-fingerprint', '-sha256', '-nameopt', 'RFC2253', '-dateopt', 'iso_8601', pem=pem)
    if not ok:
        return [Section(title, [('Read', 'OpenSSL could not read it as a certificate')])] if pem else []
    fields = dict(line.split('=', 1) for line in out.splitlines() if '=' in line)
    rows = [('Subject', fields.get('subject', '')), ('Issuer', fields.get('issuer', ''))]
    if fields.get('subject') == fields.get('issuer'):
        rows.append(('Self-signed', 'yes (subject is the issuer)'))
    rows.append(('Serial', fields.get('serial', '')))
    rows += _validity(fields.get('notBefore', ''), fields.get('notAfter', ''))
    _, full = _run(api, 'x509', *source, '-noout', '-text', '-nameopt', 'RFC2253', pem=pem)
    rows += _facts(full) + _extensions(full)
    fingerprint = next((value for key, value in fields.items() if key.lower().startswith('sha256 fingerprint')), '')
    rows.append(('SHA-256 fingerprint', fingerprint))
    return [Section(title, rows), Section(f'{title}: OpenSSL text', text=full.strip())]


def _request(api, title, pem=None, der=None):
    source = ['-inform', 'DER', '-in', der] if der else []
    ok, out = _run(api, 'req', *source, '-noout', '-subject', '-nameopt', 'RFC2253', pem=pem)
    if not ok:
        return [Section(title, [('Read', 'OpenSSL could not read it as a request')])] if pem else []
    verified, _ = _run(api, 'req', *source, '-noout', '-verify', pem=pem)
    _, full = _run(api, 'req', *source, '-noout', '-text', '-nameopt', 'RFC2253', pem=pem)
    rows = [('Subject', out.split('=', 1)[1].strip() if '=' in out else out.strip()),
            ('Self-signature', 'verifies' if verified else 'does NOT verify')]
    rows += _facts(full) + _extensions(full)
    return [Section(title, rows), Section(f'{title}: OpenSSL text', text=full.strip())]


def _modulus_hash(text):
    """The MD5 a .modulus file holds (`openssl ... -modulus | openssl md5`), or the MD5 of a raw `Modulus=...` line
    (the same value openssl md5 would give), or None."""
    found = re.search(r'\b([0-9a-f]{32})\b', text)
    if found and 'Modulus=' not in text:
        return found.group(1), None
    raw = re.search(r'^Modulus=[0-9A-Fa-f]+$', text, re.MULTILINE)
    if raw:
        digits = raw.group(0).split('=', 1)[1].lstrip('0')
        return hashlib.md5(f'{raw.group(0)}\n'.encode()).hexdigest(), len(digits) * 4  # noqa: S324 - matches openssl md5
    return None, None


def _modulus(file):
    """A .modulus file: its hash, and whether the certificate, request and key beside it (same name before the first
    dot: current.crt.modulus, current.csr.modulus, current.key.modulus) share it, as a key and what it signs must."""
    found, bits = _modulus_hash(file.absolute.read_text(encoding='utf-8', errors='replace'))
    if not found:
        return Section('Modulus', [('Read', 'no MD5 of a modulus, and no Modulus=… line')])
    rows = [('MD5 of the modulus', found)]
    if bits:
        rows.append(('Key size', f'{bits} bits (RSA)'))
    stem = file.absolute.name.split('.', 1)[0]
    siblings = sorted(path for path in file.absolute.parent.glob(f'{stem}.*.modulus') if path != file.absolute)
    for sibling in siblings:
        other, _ = _modulus_hash(sibling.read_text(encoding='utf-8', errors='replace'))
        rows.append((sibling.name, 'matches' if other == found else f'DIFFERS ({other or "unreadable"}): not the same key'))
    if siblings:
        same = all(_modulus_hash(sibling.read_text(encoding='utf-8', errors='replace'))[0] == found for sibling in siblings)
        rows.insert(1, ('Set', f'{stem}: ' + ('all match' if same else 'MISMATCH: these do not belong together')))
    return Section('Modulus', rows)


def _pkcs7(api, pem=None, der=None):
    """A PKCS #7 bundle: its chain from the leaf up, then each certificate in full. [] when it is not one (DER)."""
    source = ['-inform', 'DER', '-in', der] if der else []
    ok, out = _run(api, 'pkcs7', *source, '-print_certs', pem=pem)
    if not ok:
        return [Section('PKCS #7', [('Read', 'OpenSSL could not read it as PKCS #7')])] if pem else []
    certificates = [match.group(0) for match in BLOCK.finditer(out) if match.group(1) == 'CERTIFICATE']
    names = []
    for certificate in certificates:
        _, found = _run(api, 'x509', '-noout', '-subject', '-issuer', '-nameopt', 'RFC2253', pem=certificate)
        fields = dict(line.split('=', 1) for line in found.splitlines() if '=' in line)
        names.append((fields.get('subject', ''), fields.get('issuer', ''), certificate))
    chain = _chain(names)
    ordered = [certificate for _, _, certificate in chain]
    top = chain[-1] if chain else None
    rows = [
        ('Format', 'DER' if der else 'PEM'),
        ('Certificates', str(len(certificates))),
        ('Chain (leaf first)', ' → '.join(_common_name(subject) for subject, _, _ in chain) or 'none'),
        ('Ends in', 'a self-signed root' if top and top[0] == top[1] else f'an issuer not included: {_common_name(top[1])}' if top else '—'),
    ]
    if len(chain) < len(names):
        rows.append(('Not in the chain', ', '.join(_common_name(subject) for subject, _, c in names if c not in ordered)))
    sections = [Section('PKCS #7', rows)]
    for index, certificate in enumerate(ordered + [c for _, _, c in names if c not in ordered], 1):
        sections += _certificate(api, f'Certificate {index} of {len(certificates)}', pem=certificate)
    return sections


def _chain(names):
    """The certificates ordered leaf to root: the leaf is the one that issued none of the others."""
    issuers = {issuer for subject, issuer, _ in names if subject != issuer}
    leaves = [entry for entry in names if entry[0] not in issuers] or names[:1]
    chain, seen = [], set()
    current = leaves[0] if leaves else None
    while current and current[0] not in seen:
        chain.append(current)
        seen.add(current[0])
        if current[0] == current[1]:
            break
        current = next((entry for entry in names if entry[0] == current[1]), None)
    return chain


def _common_name(name):
    match = re.search(r'(?:^|,)CN=([^,]+)', name or '')
    return match.group(1) if match else name or '?'


def _der(file, api):
    """A file without PEM blocks: a DER certificate, request or PKCS #7 bundle, else nothing to say."""
    path = str(file.absolute)
    found = (_certificate(api, 'Certificate (DER)', der=path) or _request(api, 'Certificate request (DER)', der=path)
             or _pkcs7(api, der=path))
    return found or Section('Certificate', [('Read', 'no PEM block, and not a DER certificate, request or PKCS #7')])


def _facts(text):
    rows = []
    for label, pattern in KEY_FACTS.items():
        match = re.search(pattern, text)
        if match:
            rows.append((label, match.group(1).strip()))
    if not any(label == 'Key algorithm' for label, _ in rows):
        first = text.strip().splitlines()[0] if text.strip() else ''
        if 'Public-Key' in first or 'Private-Key' in first:
            rows.insert(0, ('Key algorithm', first.split('Public-Key')[0].split('Private-Key')[0].strip() or 'see size'))
    return rows


def _extensions(text):
    """Every extension as a row: its name (critical marked) and its value lines. Names sit at the block's first
    indentation, values deeper."""
    section = re.search(r'(?:X509v3 extensions|Requested Extensions):\n(.*?)(?=\n\s*Signature (?:Algorithm|Value)|\Z)', text, re.DOTALL)
    if not section:
        return []
    lines = [line.rstrip() for line in section.group(1).splitlines() if line.strip()]
    if not lines:
        return []
    indent = len(lines[0]) - len(lines[0].lstrip())
    rows = []
    for line in lines:
        depth = len(line) - len(line.lstrip())
        if depth < indent:
            break
        if depth == indent:
            name = line.strip()
            critical = name.endswith(': critical')
            rows.append([name.removesuffix(': critical').rstrip(':') + (' (critical)' if critical else ''), []])
        elif rows:
            rows[-1][1].append(line.strip())
    return [(name, '; '.join(values)) for name, values in rows]


def _validity(start, end):
    rows = [('Valid from', start), ('Valid until', end)]
    try:
        until = datetime.fromisoformat(end.replace('Z', '+00:00'))
    except ValueError:
        return rows
    days = (until - datetime.now(timezone.utc)).days
    rows.append(('Days left', f'{days}' if days >= 0 else f'EXPIRED {-days} days ago'))
    return rows
