"""A file's language: by its name, then its extension, then its #! line.

Plugins filter on it (LANGUAGES), and the UI colours by it: static/js/modes.js maps each language to a
CodeMirror mode. A language missing here gets no colours and no language plugins. 'ansi' is any other text
holding terminal colour codes (a saved `terraform plan` output, a log): the editor shows the colours and hides
the codes.
"""

import re

BY_NAME = {
    'Dockerfile': 'dockerfile',
    'Containerfile': 'dockerfile',
    'Makefile': 'shell',
    'Jenkinsfile': 'groovy',
    'Gemfile': 'ruby',
    'Rakefile': 'ruby',
    'CMakeLists.txt': 'cmake',
    'nginx.conf': 'nginx',
    '.bashrc': 'shell',
    '.bash_profile': 'shell',
    '.profile': 'shell',
    '.zshrc': 'shell',
    '.zprofile': 'shell',
    '.zshenv': 'shell',
    '.env': 'properties',
    '.gitconfig': 'properties',
    '.editorconfig': 'properties',
    '.gitignore': 'shell',
    '.dockerignore': 'shell',
}
BY_EXTENSION = {
    'py': 'python', 'pyi': 'python',
    'tf': 'terraform', 'tfvars': 'terraform', 'hcl': 'terraform',
    'json': 'json',
    'js': 'javascript', 'mjs': 'javascript', 'cjs': 'javascript',
    'ts': 'typescript',
    'xml': 'xml', 'xsd': 'xml', 'wsdl': 'xml', 'svg': 'xml', 'plist': 'xml',
    'html': 'html', 'htm': 'html',
    'j2': 'jinja2', 'jinja': 'jinja2', 'jinja2': 'jinja2',
    'yml': 'yaml', 'yaml': 'yaml',
    'md': 'markdown',
    'sh': 'shell', 'zsh': 'shell', 'bash': 'shell', 'ksh': 'shell',
    'css': 'css', 'scss': 'scss',
    'sql': 'sql',
    'toml': 'toml',
    'pl': 'perl', 'pm': 'perl', 't': 'perl',
    'c': 'c', 'h': 'c',
    'cc': 'cpp', 'cpp': 'cpp', 'cxx': 'cpp', 'hpp': 'cpp', 'hh': 'cpp',
    'm': 'objectivec',
    'java': 'java',
    'kt': 'kotlin', 'kts': 'kotlin',
    'scala': 'scala',
    'cs': 'csharp',
    'go': 'go',
    'rs': 'rust',
    'rb': 'ruby',
    'lua': 'lua',
    'php': 'php',
    'ini': 'properties', 'cfg': 'properties', 'conf': 'properties', 'properties': 'properties', 'env': 'properties',
    'diff': 'diff', 'patch': 'diff',
    'groovy': 'groovy', 'gradle': 'groovy',
    'proto': 'protobuf',
    'ps1': 'powershell', 'psm1': 'powershell',
    'cmake': 'cmake',
    'swift': 'swift',
    'r': 'r',
    'hs': 'haskell',
    'erl': 'erlang',
    'clj': 'clojure', 'cljs': 'clojure', 'edn': 'clojure',
    'dockerfile': 'dockerfile',  # local.Dockerfile, app.dockerfile (the extension is matched in lower case)
    'pem': 'pem', 'crt': 'pem', 'cer': 'pem', 'csr': 'pem', 'key': 'pem', 'p7b': 'pem', 'p7c': 'pem',
}
# The interpreter a #! line names (`#!/usr/bin/env perl -w` -> perl).
BY_INTERPRETER = {
    'sh': 'shell', 'bash': 'shell', 'zsh': 'shell', 'ksh': 'shell', 'dash': 'shell',
    'perl': 'perl',
    'python': 'python', 'python3': 'python',
    'node': 'javascript',
    'ruby': 'ruby',
    'lua': 'lua',
    'php': 'php',
    'pwsh': 'powershell',
}
SHEBANG = re.compile(r'#!\s*(\S+)(?:\s+(\S+))?')


def language_of(path: str, text: str = '') -> str | None:
    """The language of the file at `path` (any form, only its name counts), or None."""
    name = path.rsplit('/', 1)[-1]
    if name in BY_NAME:
        return BY_NAME[name]
    if name.startswith(('Dockerfile', 'Containerfile')):
        return 'dockerfile'
    if name.startswith('.env.'):
        return 'properties'
    extension = name.rsplit('.', 1)[-1].lower() if '.' in name else ''
    if extension in BY_EXTENSION:
        return BY_EXTENSION[extension]
    match = SHEBANG.match(text)
    if not match:
        # Text with terminal colours (a saved plan's output, a log): shown with its colours, codes hidden.
        return 'ansi' if '\x1b[' in text else None
    program = match.group(2) if match.group(1).endswith('/env') else match.group(1)
    return BY_INTERPRETER.get((program or '').rsplit('/', 1)[-1])
