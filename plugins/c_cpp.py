"""C and C++: a syntax check with the compiler on the text on stdin (gcc -fsyntax-only -x c -, or clang), while
typing and on open. Errors refuse a save; warnings (-Wall) are only shown. A .h is checked as C++ when it
mentions class, namespace or template, else as C. The Info view: the includes, the defines, the compiler used
and whether the file passed.
Files: *.c, *.h, *.cc, *.cpp, *.cxx, *.hpp, *.hh (languages c, cpp).
Settings: cc (name or path; default: the first of gcc, clang, cc in PATH)."""

import re

from editor.lint import parse_diagnostics, run_stdin
from editor.plugin_api import Section

LANGUAGES = {'c', 'cpp'}
INCLUDE = re.compile(r'^\s*#\s*include\s*[<"]([^>"]+)[>"]', re.MULTILINE)
DEFINE = re.compile(r'^\s*#\s*define\s+(\w+)', re.MULTILINE)
CPP_HINT = re.compile(r'\b(?:class|namespace|template)\b')


def _cc(api):
    configured = api.settings.get('cc')
    for name in ([configured] if configured else ['gcc', 'clang', 'cc']):
        found = api.which(str(name))
        if found:
            return found
    return None


def check(api):
    return None if _cc(api) else 'no C compiler: install gcc or clang, or set cc in [plugins.c_cpp]'


def _language(file, text):
    if file.language == 'cpp':
        return 'c++'
    if file.path.endswith(('.h', '.hh')) and CPP_HINT.search(text):
        return 'c++'
    return 'c'


def problems(api, file, text):
    result = run_stdin(api, [_cc(api), '-fsyntax-only', '-Wall', '-x', _language(file, text), '-'], text, timeout=30)
    return parse_diagnostics(result.stderr)


def on_file_changed(event, api):
    api.report(event.file, problems(api, event.file, event.data['text']))


def on_file_read(event, api):
    api.report(event.file, problems(api, event.file, api.read(event.file)))


def file_info(file, api):
    text = api.read(file)
    found = problems(api, file, text)
    includes = INCLUDE.findall(text)
    defines = DEFINE.findall(text)
    rows = [
        ('Syntax', f'{sum(p.severity == "error" for p in found)} error(s), {sum(p.severity == "warning" for p in found)} warning(s)' if found else 'passes'),
        ('Checked as', _language(file, text)),
        ('Compiler', _cc(api).rsplit('/', 1)[-1]),
        ('Includes', f'{len(includes)}' + (f": {', '.join(includes[:10])}" if includes else '')),
        ('Defines', f'{len(defines)}' + (f": {', '.join(defines[:10])}" if defines else '')),
    ]
    return Section('C/C++', rows)
