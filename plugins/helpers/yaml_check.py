"""Run by the plugins' Python (make plugins-venv), never imported by the editor: lint YAML from stdin with
yamllint and describe its documents with PyYAML's safe loader (no tags run, nothing constructed but plain data).

argv: [path inside the worktree, yamllint config file or ""]. Answers JSON on stdout:
{"yamllint": "1.38.0", "problems": [{"line", "column", "level", "rule", "message"}], "documents": n,
 "top": [{"kind", "keys"}], "error": message or null}
"""

import json
import sys

import yaml
import yamllint
from yamllint import linter
from yamllint.config import YamlLintConfig


def main():
    path, config_file = sys.argv[1], sys.argv[2]
    text = sys.stdin.read()
    config = YamlLintConfig(file=config_file) if config_file else YamlLintConfig('extends: relaxed')
    problems = [
        {'line': p.line, 'column': p.column, 'level': p.level, 'rule': p.rule, 'message': p.desc}
        for p in linter.run(text, config, path)
    ]
    answer = {'yamllint': yamllint.__version__, 'problems': problems, 'documents': 0, 'top': [], 'error': None}
    try:
        documents = list(yaml.safe_load_all(text))
    except yaml.YAMLError as error:
        answer['error'] = str(error).splitlines()[0]
    else:
        answer['documents'] = len(documents)
        for document in documents[:10]:
            kind = type(document).__name__
            keys = list(document)[:40] if isinstance(document, dict) else []
            answer['top'].append({'kind': {'dict': 'mapping', 'list': 'sequence', 'NoneType': 'empty'}.get(kind, kind), 'keys': [str(k) for k in keys]})
    json.dump(answer, sys.stdout)


if __name__ == '__main__':
    main()
