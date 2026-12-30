"""Worktree → Agent CLI: ask the agent CLI on the system headlessly.

One question is one headless run of the harness CLI (`vibe -p "…" --output json`, `claude -p …`) with the
worktree as its working directory, so the agent reads the repo with its own tools and loads the repo's
AGENTS.md/skills like any session there. The editor builds the prompt: a short preamble with what it knows
(branch, changed files, open LLM notes) plus the question, and an optional `/skill` prefix to trigger a skill.

The last session id per worktree is kept in the db, and follow-ups (resume: true) pass it back, so a follow-up
continues the same session with its context instead of starting empty. The spawned agent can call back into
this editor over MCP: LGP7_MCP_TOKEN is put in its environment (never in the prompt).

The answer is the CLI's `--output json` result (parsed for result/session_id/usage when it is JSON, the raw
stdout otherwise). Nothing streams: the HTTP call returns when the run is done.

What a run may do without asking is the agent_permission setting: "edits" (the default — read-only tools plus the
editor's MCP, file edits auto-accepted), "ask" (every other tool call parks the run and shows a yes/no modal in the
editor page, answered through the approve MCP tool) or "all" (auto-approve everything). The ask modal is claude's
flow (--permission-prompt-tool mcp__lgp7-ide__approve): a headless vibe run has no approval UI, so for vibe "ask"
resolves every prompt to deny — use "edits" or "all" with vibe. Whether the run gets the
editor's MCP server at all is the agent_mcp behaviour ("on"/"off", a Behaviors-page toggle; claude only — vibe has
no per-run MCP flag). Each run is its own process group, killed whole on timeout.
"""

import itertools
import json
import os
import shutil
import signal
import subprocess
import tempfile
import threading
from pathlib import Path

from editor import appearance, git
from editor.paths import worktree_dir

# One headless run per worktree at a time: a second --resume of the same session id would fail with
# "session already open" anyway. Different worktrees never contend — separate processes, separate session ids.
_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


def _lock_for(worktree: str) -> threading.Lock:
    with _locks_guard:
        return _locks.setdefault(worktree, threading.Lock())

ANSWER_KEYS = ('result', 'response', 'text', 'answer', 'content')
SESSION_KEYS = ('session_id', 'sessionId')

PERMISSIONS = ('edits', 'ask', 'all')
# "edits" mode's tool allowlist, per harness spelling: read-only tools plus the editor's own MCP tools (file
# edits are covered by the accept-edits permission mode itself).
EDITS_ALLOWED_CLAUDE = 'Read,Glob,Grep,LS,WebSearch,WebFetch,mcp__lgp7-ide__*'
EDITS_ENABLED_VIBE = 'read,glob,grep,ls,edit,write,multi_edit,web_fetch,web_search,mcp__lgp7-ide__*'
# The fixed part of a fresh run's context — byte-stable, so claude takes it as --append-system-prompt and only the
# worktree's facts (branch, changed files, open notes) go in the user message.
PREAMBLE_FIXED = (
    'You are running headless, started by the LGP7 editor.\n'
    'The LGP7 editor MCP server (lgp7-ide) is configured in this harness; its token is in the '
    'LGP7_MCP_TOKEN env var — use list_notes / reply_note / refresh when relevant. Answer directly; '
    'do not explore unless asked.'
)
# How long an "ask" permission prompt waits for the page's yes/no before it is denied.
APPROVE_TIMEOUT_SEC = 600.0


# A harness chosen on the Agent CLI page (PUT /api/agent-settings): it applies at once, and is also written to
# settings.user.toml by the API, so it survives a restart.
_cli_override: str | None = None
_override_guard = threading.Lock()


def set_agent_cli(value: str | None) -> None:
    global _cli_override
    with _override_guard:
        _cli_override = value


def agent_cli_value(settings) -> str:
    """The agent_cli in effect: the page's choice when one was set this run, else the setting."""
    with _override_guard:
        return _cli_override or settings.agent_cli


_permission_override: str | None = None


def set_agent_permission(value: str | None) -> None:
    global _permission_override
    with _override_guard:
        _permission_override = value


def agent_permission_value(settings) -> str:
    """The agent_permission in effect: the page's choice when one was set this run, else the setting."""
    with _override_guard:
        value = _permission_override or settings.agent_permission
    return value if value in PERMISSIONS else 'edits'


# Harness CLIs the editor can drive headless (a vibe/claude-shaped argv for the first two, a generic
# `-p <prompt> --output json` for the rest). The Agent CLI page's dropdown offers 'auto', every one of these
# found on PATH, and the extra paths from the agent_cli_paths setting.
KNOWN_CLIS = ('vibe', 'claude', 'codex', 'aider', 'gemini', 'amp', 'goose', 'opencode')


def cli_choices(settings) -> list[str]:
    """The dropdown's options: 'auto', the known harness CLIs found on PATH, the agent_cli_paths entries, and
    the current choice when it is none of those (a path set by hand in settings.user.toml)."""
    choices = ['auto', *[name for name in KNOWN_CLIS if shutil.which(name)], *settings.agent_cli_paths]
    current = agent_cli_value(settings)
    if current and current not in choices:
        choices.append(current)
    return list(dict.fromkeys(choices))


def _cli(settings) -> str | None:
    """The harness binary: the agent_cli setting, or the first of vibe/claude on PATH."""
    chosen = agent_cli_value(settings)
    if chosen and chosen != 'auto':
        return chosen if os.sep in chosen else shutil.which(chosen) or chosen
    for name in ('vibe', 'claude'):
        found = shutil.which(name)
        if found:
            return found
    return None


def _vibe_argv(cli: str, repo: Path, prompt: str, resume: str | None, settings, permission: str,
               system: str | None, mcp_config: str | None) -> list[str]:
    args = [cli, '--workdir', str(repo), '--trust', '-p', prompt, '--output', 'json',
            '--max-turns', str(settings.agent_max_turns), '--max-price', str(settings.agent_max_price)]
    if permission == 'all':
        args.append('--auto-approve')  # headless has no approval UI: without this, tools that would ask are denied
    elif permission == 'edits':
        args += ['--agent', 'accept-edits', '--enabled-tools', EDITS_ENABLED_VIBE]
    else:  # ask — vibe prompts on its own stdin, which a headless run does not have; the editor's modal flow is claude's
        args += ['--agent', 'ask']
    # this vibe build has no per-run --model or --mcp-config flag; both stay with the CLI's own config
    if resume:
        args += ['--resume', resume]
    return args


def _claude_argv(cli: str, repo: Path, prompt: str, resume: str | None, settings, permission: str,
                 system: str | None, mcp_config: str | None) -> list[str]:
    # claude's own flags: --output-format json (not vibe's --output), no --cwd (the process runs with cwd=
    # already), --max-budget-usd for the price cap (no --max-turns).
    args = [cli, '-p', prompt, '--output-format', 'json', '--max-budget-usd', str(settings.agent_max_price)]
    if permission == 'all':
        args += ['--permission-mode', 'bypassPermissions']  # auto-approve: a headless run cannot answer a prompt
    elif permission == 'edits':
        args += ['--permission-mode', 'acceptEdits', '--allowedTools', EDITS_ALLOWED_CLAUDE]
    else:  # ask: every other tool call goes through the editor's approve MCP tool, shown as a yes/no modal in the page
        args += ['--permission-prompt-tool', 'mcp__lgp7-ide__approve']
    if system:
        args += ['--append-system-prompt', system]
    if settings.agent_model:
        args += ['--model', settings.agent_model]
    if mcp_config:  # per-run MCP: only what the file says (--strict-mcp-config), the token by env reference
        args += ['--mcp-config', mcp_config, '--strict-mcp-config']
    if resume:
        args += ['--resume', resume]
    return args


def _generic_argv(cli: str, repo: Path, prompt: str, resume: str | None, settings, permission: str,
                  system: str | None, mcp_config: str | None) -> list[str]:
    return [cli, '-p', prompt, '--output', 'json']  # best effort for another harness


# One argv builder per harness kind, found by the binary's name.
_ADAPTERS = {'vibe': _vibe_argv, 'claude': _claude_argv}


def _adapter_of(cli: str) -> str:
    name = Path(cli).name
    if 'vibe' in name:
        return 'vibe'
    if 'claude' in name:
        return 'claude'
    return 'other'


def _argv(cli: str, repo: Path, prompt: str, resume: str | None, settings, permission: str = 'edits',
          system: str | None = None, mcp_config: str | None = None) -> list[str]:
    return _ADAPTERS.get(_adapter_of(cli), _generic_argv)(cli, repo, prompt, resume, settings, permission,
                                                         system, mcp_config)


def _mcp_config_path(settings, mcp_on: bool) -> Path:
    """claude's per-run MCP config file (a temp file, gone after the run): with the agent_mcp behaviour on, ONLY
    the editor's server — its token by env reference, so the token never lands in a file; off, an empty list."""
    if mcp_on:
        config = {'mcpServers': {'lgp7-ide': {
            'type': 'http',
            'url': f'http://127.0.0.1:{settings.port}/mcp',
            'headers': {'Authorization': 'Bearer ${LGP7_MCP_TOKEN}'},
        }}}
    else:
        config = {'mcpServers': {}}
    handle = tempfile.NamedTemporaryFile('w', prefix='lgp7-mcp-', suffix='.json', delete=False, encoding='utf-8')
    json.dump(config, handle)
    handle.close()
    return Path(handle.name)


def _dir_of(raw) -> Path | None:
    """A harness_cwd value as an existing folder, or None."""
    text = str(raw or '').strip()
    if not text:
        return None
    try:
        candidate = Path(text).expanduser().resolve()
    except OSError:
        return None
    return candidate if candidate.is_dir() else None


def _harness_dir(ctx, worktree: str, base: Path) -> Path:
    """The directory the harness starts in for this worktree: the [worktrees."<name>"] harness_cwd setting (read
    live from the settings files) when it names an existing folder — e.g. a parent directory holding several
    checkouts — else the worktree itself. When the DEFAULT worktree's table sets harness_cwd_global = true, its
    harness_cwd is the start dir of every worktree's runs (one place to start the harness from, e.g. at work)."""
    from editor import settings as settings_module
    from editor.paths import worktree_name_of
    default = worktree_name_of(ctx.worktrees, settings_module.read_scalar('default_worktree', '') or '') or ''
    if default:
        table = settings_module.read_worktree_table(default)
        if table.get('harness_cwd_global'):
            candidate = _dir_of(table.get('harness_cwd'))
            if candidate:
                return candidate
    return _dir_of(settings_module.read_worktree_table(worktree).get('harness_cwd')) or base


def _preamble_facts(ctx, worktree: str, base: Path, run_dir: Path | None = None) -> str:
    """What the editor knows about the worktree, injected so a *fresh* session starts with context. A resumed
    session already has it — resending would only duplicate it in the transcript."""
    lines = [f'worktree: {worktree}']
    if run_dir is not None and run_dir != base:
        lines.append(f'harness cwd: {run_dir}')
    if worktree not in ctx.worktrees.directories:
        lines.append(f'branch: {git.branch(base)}')
        changed = [c['path'] for c in git.changes(base)]
        if changed:
            lines.append('changed files: ' + ', '.join(changed[:20]) + (' …' if len(changed) > 20 else ''))
    if ctx.session:
        open_notes = sum(1 for n in ctx.session.summaries() if n['worktree'] == worktree)  # the count only: no parsing
        if open_notes:
            lines.append(f'llm notes open on this worktree: {open_notes}')
    return '\n'.join(lines)


def _preamble(ctx, worktree: str, base: Path, run_dir: Path | None = None) -> str:
    """The whole fresh-run preamble in the user message (vibe and the other harnesses; claude takes the fixed
    part as --append-system-prompt and only the facts as the message)."""
    return f'{PREAMBLE_FIXED}\n{_preamble_facts(ctx, worktree, base, run_dir)}'


def _text_of(message: dict) -> str:
    """An assistant message's text: its content parts (vibe shape), or a direct text field."""
    parts = message.get('content')
    if isinstance(parts, list):
        return '\n'.join(p.get('text', '') for p in parts if isinstance(p, dict) and p.get('type') == 'text' and p.get('text'))
    return str(message.get('text') or '')


def _last_assistant(entries: list) -> str:
    """The LAST assistant message's text — a transcript carries every turn, so joining them all would repeat the
    whole conversation with the new answer at the end."""
    for entry in reversed(entries):
        if isinstance(entry, dict) and entry.get('role') == 'assistant':
            text = _text_of(entry)
            if text.strip():
                return text.strip()
        if isinstance(entry, dict) and entry.get('type') == 'message' and entry.get('role') == 'assistant':
            text = _text_of(entry)
            if text.strip():
                return text.strip()
    return ''


def _normalize_usage(usage, meta) -> dict | None:
    """One usage summary across the CLIs' shapes: cost (dollars), turns, duration_ms, token counts, how much of
    the input came from the prompt cache (cache_pct), and a total. `meta` is the object carrying the run-level
    fields (total_cost_usd, num_turns — claude puts them next to usage, not inside it)."""
    if not isinstance(usage, dict):
        usage = {}
    if not isinstance(meta, dict):
        meta = {}
    out: dict = {}
    cost = next((meta.get(k) for k in ('total_cost_usd', 'cost') if isinstance(meta.get(k), (int, float))), None)
    if cost is None:
        cost = next((usage.get(k) for k in ('total_cost_usd', 'cost') if isinstance(usage.get(k), (int, float))), None)
    if cost is not None:
        out['cost'] = cost
    for key in ('num_turns', 'duration_ms'):
        value = meta.get(key) if isinstance(meta.get(key), (int, float)) else usage.get(key)
        if isinstance(value, (int, float)):
            out[key] = value
    for src, dst in (('input_tokens', 'input_tokens'), ('output_tokens', 'output_tokens'),
                     ('cache_read_input_tokens', 'cache_read'), ('cache_creation_input_tokens', 'cache_creation')):
        if isinstance(usage.get(src), (int, float)):
            out[dst] = usage[src]
    cache_read = out.get('cache_read', 0)
    if cache_read and out.get('input_tokens'):
        out['cache_pct'] = round(100 * cache_read / (out['input_tokens'] + cache_read))
    if isinstance(usage.get('total_tokens'), (int, float)):
        out['total_tokens'] = usage['total_tokens']
    else:
        out['total_tokens'] = out.get('input_tokens', 0) + out.get('output_tokens', 0) + cache_read + out.get('cache_creation', 0)
    return out or None


def _parse(stdout: str) -> dict:
    """The CLI's --output json, or the raw stdout when it is not JSON. Picks out answer/session/usage.

    Shapes seen: an object with result/session_id/usage (claude-style), or vibe's transcript — a JSON array
    of entries, each with sessionId, and the answer in the last assistant message's text parts."""
    try:
        data = json.loads(stdout)
    except (ValueError, TypeError):
        return {'answer': stdout.strip(), 'session_id': None, 'usage': None}
    if isinstance(data, list):
        session = next((e.get('sessionId') for e in reversed(data) if isinstance(e, dict) and e.get('sessionId')), None)
        entry = next((e for e in reversed(data) if isinstance(e, dict) and isinstance(e.get('usage'), dict)), {})
        meta = next((e for e in reversed(data) if isinstance(e, dict)
                     and any(isinstance(e.get(k), (int, float)) for k in ('total_cost_usd', 'num_turns', 'duration_ms'))), {})
        return {'answer': _last_assistant(data) or stdout.strip()[:4000], 'session_id': session,
                'usage': _normalize_usage(entry.get('usage'), meta)}
    if not isinstance(data, dict):
        return {'answer': stdout.strip(), 'session_id': None, 'usage': None}
    answer = next((data[k] for k in ANSWER_KEYS if isinstance(data.get(k), str) and data[k]), None)
    if answer is None and isinstance(data.get('content'), list):  # an LLM-style content array: last assistant entry only
        answer = _last_assistant(data['content'])
    session = next((data[k] for k in SESSION_KEYS if data.get(k)), None)
    if session is None and isinstance(data.get('session'), dict):
        session = data['session'].get('id')
    return {'answer': answer or stdout.strip()[:4000], 'session_id': session, 'usage': _normalize_usage(data.get('usage'), data)}


def run(ctx, body: dict) -> dict:
    """POST /api/agent/run: {worktree, prompt, skill?, resume?} → one headless run. {ok, answer, session_id, usage,
    session_cost, permission} What the run may do without asking is the agent_permission setting, not the body."""
    if not ctx.settings.agent_enabled:
        return {'ok': False, 'error': 'the agent endpoint is off (agent_enabled in settings)'}
    cli = _cli(ctx.settings)
    if not cli:
        return {'ok': False, 'error': 'no agent CLI on PATH (vibe, claude); set agent_cli in settings'}
    worktree = body['worktree']
    base = worktree_dir(ctx.worktrees, worktree)
    prompt = (body.get('prompt') or '').strip()
    if not prompt:
        raise ValueError('an empty prompt asks nothing')
    if body.get('skill'):
        prompt = f"/{str(body['skill']).strip().lstrip('/')} {prompt}"
    run_dir = _harness_dir(ctx, worktree, base)
    lock = _lock_for(worktree)
    if not lock.acquire(blocking=False):
        return {'ok': False, 'error': 'a run is already in progress for this worktree'}
    try:
        return _run_locked(ctx, worktree, base, run_dir, cli, prompt, body)
    finally:
        lock.release()


def _kill_group(proc: subprocess.Popen) -> None:
    """Kill the run's whole process group (start_new_session made it its own), then reap it: the CLI and anything
    it spawned go together."""
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError):
        proc.kill()
    try:
        proc.communicate(timeout=10)
    except (subprocess.TimeoutExpired, OSError):
        pass


def _run_locked(ctx, worktree: str, base: Path, run_dir: Path, cli: str, prompt: str, body: dict) -> dict:
    resume = ctx.session.agent_session(worktree) if (body.get('resume') and ctx.session) else None
    permission = agent_permission_value(ctx.settings)
    kind = _adapter_of(cli)
    if resume:
        # the session already carries the context from its earlier turns — only say where we are
        full = f'(follow-up in worktree {worktree})\n\n{prompt}'
        system = None
    else:
        facts = _preamble_facts(ctx, worktree, base, run_dir)
        system = PREAMBLE_FIXED if kind == 'claude' else None  # claude takes the fixed part as its system prompt
        full = f'{facts}\n\n{prompt}' if system else f'{PREAMBLE_FIXED}\n{facts}\n\n{prompt}'
    # claude gets a per-run MCP config: the agent_mcp behaviour on — only the editor's server, token by env ref;
    # off — an empty server list. vibe has no per-run flag, so the toggle does not reach it.
    mcp_config = None
    if kind == 'claude':
        mcp_config = _mcp_config_path(ctx.settings, appearance.read().get('agent_mcp', 'on') == 'on')
    argv = _argv(cli, run_dir, full, resume, ctx.settings, permission=permission, system=system,
                 mcp_config=str(mcp_config) if mcp_config else None)
    env = {**os.environ, 'LGP7_MCP_TOKEN': ctx.mcp_token}
    if resume:
        # The Rust TUI build rejects `-p` with `--resume`; the classic Python CLI accepts it. Resume via it.
        env['VIBE_CLI'] = 'python'
    try:
        proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                env=env, cwd=run_dir, start_new_session=True)
    except OSError as error:
        if mcp_config:
            mcp_config.unlink(missing_ok=True)
        return {'ok': False, 'error': f'could not start {cli}: {error}'}
    try:
        out, err = proc.communicate(timeout=ctx.settings.agent_timeout_sec)
    except subprocess.TimeoutExpired:
        _kill_group(proc)
        return {'ok': False, 'error': f'the run timed out after {ctx.settings.agent_timeout_sec:.0f}s'}
    finally:
        if mcp_config:
            mcp_config.unlink(missing_ok=True)
    parsed = _parse(out)
    if proc.returncode != 0 and not parsed['answer']:
        parsed['answer'] = (err or out).strip()[:2000] or f'exit code {proc.returncode}'
    cost = float((parsed['usage'] or {}).get('cost') or 0)
    if parsed['session_id'] and ctx.session:
        ctx.session.set_agent_session(worktree, parsed['session_id'], cost)
    return {'ok': True, 'answer': parsed['answer'], 'session_id': parsed['session_id'], 'usage': parsed['usage'],
            'session_cost': ctx.session.agent_session_cost(worktree) if ctx.session else None,
            'cli': Path(cli).name, 'resumed': bool(resume), 'permission': permission}


# "ask" permission mode: the harness calls the MCP approve tool; the call parks here until the editor page answers
# (PUT /api/agent/approve, its yes/no modal) or the timeout denies it.
_approvals: dict[int, dict] = {}
_approvals_guard = threading.Lock()
_approvals_seq = itertools.count(1)


def request_approval(ctx, tool: str, inp: dict) -> bool:
    """Park one permission prompt until the editor page answers it. False when nothing answers in time (deny)."""
    with _approvals_guard:
        approval_id = next(_approvals_seq)
        entry = {'event': threading.Event(), 'allow': False}
        _approvals[approval_id] = entry
    if ctx.bus is not None:
        ctx.bus.post({'kind': 'command', 'action': 'agent_approve', 'id': approval_id, 'tool': tool,
                      'input': json.dumps(inp, ensure_ascii=False)[:800]})
    answered = entry['event'].wait(APPROVE_TIMEOUT_SEC)
    with _approvals_guard:
        _approvals.pop(approval_id, None)
    return answered and entry['allow']


def answer_approval(approval_id: int, allow: bool) -> bool:
    """The page's yes/no; True when a prompt was waiting for it."""
    with _approvals_guard:
        entry = _approvals.get(approval_id)
        if entry is not None:
            entry['allow'] = bool(allow)
            entry['event'].set()
    return entry is not None


def reset(ctx, body: dict) -> dict:
    """POST /api/agent/reset: {worktree} → forget the stored session, the next run starts fresh."""
    worktree_dir(ctx.worktrees, body['worktree'])
    if ctx.session:
        ctx.session.clear_agent_session(body['worktree'])
    return {'ok': True}
