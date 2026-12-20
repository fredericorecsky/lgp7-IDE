"""The MCP token from the command line: `make mcp-token`, `make mcp-token-new`, `make mcp-config`.

python -m editor.mcp_token            the token (made when missing)
python -m editor.mcp_token --new      a new token, replacing the old one (a running editor needs a restart)
python -m editor.mcp_token --config   a client configuration, JSON, with the URL and the token filled in
"""

import json
import sys

from editor.settings import HOST, MCP_TOKEN_FILE, load_settings, mcp_token


def main(argv: list[str]) -> int:
    if '--new' in argv:
        MCP_TOKEN_FILE.unlink(missing_ok=True)
        mcp_token()
        print(f'New token in {MCP_TOKEN_FILE.name}. Restart the editor (make stop && make run) and give the new token to every MCP client.', file=sys.stderr)
        return 0
    token = mcp_token()
    if '--config' in argv:
        url = f'http://{HOST}:{load_settings().port}/mcp'
        print(json.dumps({'mcpServers': {'lgp7-ide': {'type': 'http', 'url': url, 'headers': {'Authorization': f'Bearer {token}'}}}}, indent=2))
    else:
        print(token)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
