"""Python syntax: underlines what does not compile while typing, refuses a save that does not compile, and
describes the module in the Info view (classes, functions, imports, docstring).

Compiles and parses with the editor's own Python (no code runs), so syntax newer than that Python is refused too.
Settings: none.
"""

import ast
import platform

from editor.plugin_api import Problem, Section, Verdict

LANGUAGES = {'python'}


def problems(text, path):
    try:
        compile(text, path, 'exec', dont_inherit=True)
    except SyntaxError as error:
        line = error.lineno or 1
        return [
            Problem(
                line=line,
                column=error.offset or 1,
                end_line=error.end_lineno if error.end_lineno and error.end_lineno >= line else None,
                end_column=error.end_offset if error.end_offset and error.end_offset > 0 else None,
                message=error.msg,
            )
        ]
    return []


def before_save(file, text, api):
    return Verdict(problems=problems(text, file.path))


def on_file_changed(event, api):
    api.report(event.file, problems(event.data['text'], event.file.path))


def file_info(file, api):
    text = api.read(file)
    found = problems(text, file.path)
    rows = [('Syntax', f'line {found[0].line}: {found[0].message}' if found else 'compiles'), ('Checked with', f'Python {platform.python_version()}')]
    if found:
        return Section('Python', rows)
    tree = ast.parse(text)
    top = tree.body
    imports = sorted({alias.name.split('.')[0] for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
                     | {node.module.split('.')[0] for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and node.module})
    functions = [node for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))]
    rows += [
        ('Classes', str(sum(isinstance(node, ast.ClassDef) for node in ast.walk(tree)))),
        ('Functions', f'{len(functions)} ({sum(isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) for node in top)} at the top level)'),
        ('Imports', ', '.join(imports) or 'none'),
        ('Runs as a script', 'yes' if 'if __name__ ==' in text else 'no'),
    ]
    docstring = ast.get_docstring(tree)
    if docstring:
        rows.append(('Docstring', docstring.strip().splitlines()[0]))
    return Section('Python', rows)
