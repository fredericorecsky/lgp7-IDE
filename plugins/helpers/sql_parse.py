"""Run by the plugins' Python (make plugins-venv), never imported by the editor: parse SQL from stdin with
PostgreSQL's own parser (pglast, libpg_query) and answer JSON on stdout.

{"postgres": "18.6", "pglast": "8.9", "error": {"message", "offset"} or null, "statements": [{"kind", "offset"}]}
Offsets are byte offsets into the UTF-8 text.
"""

import json
import sys

import pglast
from pglast import parser


def main():
    text = sys.stdin.read()
    answer = {
        'postgres': '.'.join(str(part) for part in parser.get_postgresql_version()),
        'pglast': pglast.__version__.lstrip('v'),
        'error': None,
        'statements': [],
    }
    try:
        statements = parser.parse_sql(text)
    except parser.ParseError as error:
        message, offset = (list(error.args) + [0])[:2]
        answer['error'] = {'message': str(message), 'offset': int(offset or 0)}
    else:
        answer['statements'] = [{'kind': type(raw.stmt).__name__, 'offset': raw.stmt_location} for raw in statements]
    json.dump(answer, sys.stdout)


if __name__ == '__main__':
    main()
