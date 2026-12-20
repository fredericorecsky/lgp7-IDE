# Security

## Reporting

Report a vulnerability privately to the maintainer, not in a public issue. A contact address will be given here
once the project has a public home. Say what is affected, how to reproduce it, and what it allows.

## What the editor is

A single-user tool: one person, on their own machine, editing their own files. It is not meant to be exposed to
a network or shared between users, and it has no accounts.

## What it protects against

| Threat | Defence |
|---|---|
| A web page in the same browser driving the editor | listens on 127.0.0.1 only; every request's Host, Origin and Sec-Fetch-Site are checked; API calls need a custom header a cross-site request cannot send |
| Reading or writing outside a worktree | every path is resolved and confined to the worktree; `.git` is never served or written; symlinks are resolved before the check |
| Script in a previewed file (Markdown, SVG, HTML) | the Markdown preview is a sandboxed frame without an origin, with only its own nonce'd scripts; rendered files are served with a sandboxing Content Security Policy (PDFs excepted: Chrome shows them only unsandboxed, in its own viewer, which runs no page scripts) |
| Tampered third-party code | everything the page loads is vendored from pinned versions and recorded in `static/vendor/SHA256SUMS`; `make vendor-check` verifies every file; the page's Content Security Policy allows nothing else |
| Tampered Python packages | locked with hashes and installed with `--require-hashes`; new locks take no release younger than two weeks |
| Another program on the machine using MCP | MCP needs a bearer token stored readable by its owner only; browsers are refused on `/mcp` |
| An LLM changing files through MCP | MCP tools read and open or close tabs; none saves, creates, stages or commits |

## Plugins

Plugins run on the server with the user's rights. Each one's docstring says what it runs; the shipped ones:

- write no file themselves (a formatter's text goes back to the editor, which saves it when the user does);
- run external programs only through `api.run`: an argument list, no shell, a timeout;
- read secrets' public parts only: keys are fingerprinted, never shown; Terraform plans and state show addresses
  and actions, never values; Compose environments are never shown;
- run only read-only Docker commands and only `terraform fmt` on standard input;
- make outbound requests only in `dependencies` (PyPI's public JSON API: package names and versions) and `github`
  (the user's own `gh`).

A plugin is Python code: enable only plugins you trust, as you would any program.

## Out of scope

- Anyone who can run code as the user: they can read the files and the MCP token directly.
- Exposing the editor beyond 127.0.0.1 (for example through a proxy): unsupported.
- The safety of the files themselves (an object array in a `.npy`, a Makefile's commands): the editor describes
  them and never runs or loads them.
