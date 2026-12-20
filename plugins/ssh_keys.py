"""Keys: SSH public keys, OpenSSH private keys, SSH certificates, authorized_keys and known_hosts, and PGP keys, in the
Info view: what identifies them, never their material.

SSH: `ssh-keygen -l` (type, bits, SHA-256 and MD5 fingerprints, comment) and, for certificates, `ssh-keygen -L`
(key ID, serial, validity and days left, principals, signing CA, options, extensions). An OpenSSH private key is
fingerprinted from its public half, which the format keeps unencrypted, and the plugin says whether it is
passphrase-protected by reading the key's header: no passphrase is asked, nothing of the private key is shown.
PGP (ASCII-armoured): `gpg --show-keys` in a throwaway home folder, so the user's keyring is never read or
changed: algorithm, size, fingerprint, user IDs, creation and expiry, subkeys.
Settings: none.
"""

import base64
import re
import shutil
import tempfile
from datetime import datetime

from editor.plugin_api import Section

KNOWN_FILES = {'authorized_keys', 'authorized_keys2', 'known_hosts', 'known_hosts2'}
PUBLIC_START = re.compile(r'^(?:[^\s#]+\s+)?(ssh-(?:rsa|dss|ed25519)|ecdsa-sha2-\S+|sk-\S+)\s+[A-Za-z0-9+/=]+', re.MULTILINE)
OPENSSH_PRIVATE = re.compile(r'-----BEGIN OPENSSH PRIVATE KEY-----\s*(.*?)\s*-----END OPENSSH PRIVATE KEY-----', re.DOTALL)
PGP = re.compile(r'-----BEGIN PGP (PUBLIC|PRIVATE) KEY BLOCK-----')
GPG_ALGORITHMS = {'1': 'RSA', '16': 'Elgamal', '17': 'DSA', '18': 'ECDH', '19': 'ECDSA', '22': 'EdDSA'}


def _kind(file, head):
    name = file.path.rsplit('/', 1)[-1]
    if name.endswith('-cert.pub'):
        return 'certificate'
    if OPENSSH_PRIVATE.search(head):
        return 'private'
    if PGP.search(head):
        return 'pgp'
    if name.endswith('.pub') or name in KNOWN_FILES or PUBLIC_START.search(head):
        return 'public'
    return None


def file_info(file, api):
    try:
        head = file.absolute.read_bytes()[:200_000].decode('utf-8')
    except (UnicodeDecodeError, OSError):
        return None
    kind = _kind(file, head)
    if kind is None:
        return None
    if kind == 'pgp':
        return _pgp(api, file)
    if not api.which('ssh-keygen'):
        return Section('Key', [('Read', 'ssh-keygen not found')])
    if kind == 'certificate':
        return [_certificate(api, file), _fingerprints(api, file, 'Key')]
    sections = [_fingerprints(api, file, 'Keys' if file.path.rsplit('/', 1)[-1] in KNOWN_FILES else 'Key')]
    if kind == 'private':
        sections.insert(0, Section('OpenSSH private key', [
            ('Passphrase', _encryption(head)),
            ('Shown', 'the public half only: the private key never leaves the file'),
        ]))
    return sections


def _keygen(api, *args):
    # Empty stdin: ssh-keygen never waits for a passphrase.
    result = api.run(['ssh-keygen', *args], input='', timeout=10)
    return result.returncode == 0, result.stdout + result.stderr


def _fingerprints(api, file, title):
    ok, sha = _keygen(api, '-l', '-f', str(file.absolute))
    if not ok:
        return Section(title, [('Read', sha.strip().splitlines()[-1] if sha.strip() else 'ssh-keygen could not read it')])
    _, md5 = _keygen(api, '-l', '-E', 'md5', '-f', str(file.absolute))
    md5s = [line.split()[1] for line in md5.splitlines() if len(line.split()) > 1]
    rows = []
    for index, line in enumerate(sha.splitlines()):
        found = re.match(r'(\d+)\s+(\S+)\s+(.*?)\s*\((\w[\w-]*)\)$', line.strip())
        if not found:
            continue
        bits, fingerprint, comment, algorithm = found.groups()
        md5_print = md5s[index] if index < len(md5s) else ''
        label = f'{algorithm} {bits}' if len(sha.splitlines()) == 1 else f'{index + 1}. {algorithm} {bits}'
        rows.append((label, f"{fingerprint}{f' · {md5_print}' if md5_print else ''}{f' · {comment}' if comment and comment != 'no comment' else ''}"))
    if len(rows) > 1:
        rows.insert(0, ('Keys', str(len(rows))))
    return Section(title, rows or [('Keys', 'none read')])


def _certificate(api, file):
    ok, out = _keygen(api, '-L', '-f', str(file.absolute))
    if not ok:
        return Section('SSH certificate', [('Read', out.strip()[-200:])])
    rows, current = [], None
    for line in out.splitlines()[1:]:
        if re.match(r'^\s{8}\S[^:]*:', line):
            key, _, value = line.strip().partition(':')
            current = [key, value.strip()]
            rows.append(current)
        elif current and line.strip():
            current[1] = f'{current[1]}, {line.strip()}'.strip(', ')
    for row in rows:
        if row[0] == 'Valid':
            row[1] += _days_left(row[1])
    return Section('SSH certificate', [(key, value or '(none)') for key, value in rows])


def _days_left(valid):
    found = re.search(r'to (\d{4}-\d{2}-\d{2}T[\d:]+)', valid)
    if not found:
        return ''
    days = (datetime.fromisoformat(found.group(1)) - datetime.now()).days
    return f' ({days} days left)' if days >= 0 else f' (EXPIRED {-days} days ago)'


def _encryption(text):
    """Whether an OpenSSH private key is passphrase-protected: the cipher named in its unencrypted header."""
    body = OPENSSH_PRIVATE.search(text).group(1)
    try:
        data = base64.b64decode(''.join(body.split()))
    except ValueError:
        return 'unknown (unreadable header)'
    magic = b'openssh-key-v1\0'
    if not data.startswith(magic):
        return 'unknown (not openssh-key-v1)'
    length = int.from_bytes(data[len(magic):len(magic) + 4], 'big')
    cipher = data[len(magic) + 4:len(magic) + 4 + length].decode('ascii', 'replace')
    return 'none: the key is not encrypted' if cipher == 'none' else f'yes ({cipher})'


def _pgp(api, file):
    gpg = api.which('gpg')
    if not gpg:
        return Section('PGP key', [('Read', 'gpg not found')])
    home = tempfile.mkdtemp(prefix='editor-gpg-')
    try:
        result = api.run([gpg, '--homedir', home, '--batch', '--no-tty', '--with-colons', '--with-fingerprint', '--show-keys', str(file.absolute)], timeout=15)
    finally:
        shutil.rmtree(home, ignore_errors=True)
    rows = []
    for line in result.stdout.splitlines():
        fields = line.split(':')
        kind = fields[0]
        if kind in ('pub', 'sec', 'sub', 'ssb'):
            algorithm = GPG_ALGORITHMS.get(fields[3], fields[3]) + (f' {fields[16]}' if len(fields) > 16 and fields[16] else '')
            created = _date(fields[5])
            expires = _date(fields[6]) or 'never'
            if expires != 'never' and expires < datetime.now().strftime('%Y-%m-%d'):
                expires += ' (EXPIRED)'
            role = {'pub': 'Primary key', 'sec': 'Primary key (secret)', 'sub': 'Subkey', 'ssb': 'Subkey (secret)'}[kind]
            rows.append([role, f"{algorithm} {fields[2]} bits · created {created} · expires {expires} · usage {fields[11] or '—'}"])
        elif kind == 'fpr' and rows:
            rows[-1][1] += f' · {fields[9]}'
        elif kind == 'uid':
            rows.append(['User ID', fields[9]])
    if not rows:
        return Section('PGP key', [('Read', (result.stderr.strip().splitlines() or ['gpg could not read it'])[-1])])
    return Section('PGP key', [tuple(row) for row in rows])


def _date(stamp):
    if not stamp:
        return ''
    if stamp.isdigit():
        return datetime.fromtimestamp(int(stamp)).strftime('%Y-%m-%d')
    return stamp[:10]
