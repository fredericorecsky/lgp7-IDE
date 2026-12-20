"""GitHub: the pull request of the worktree's branch, through the user's own gh (installed and logged in).

Asks again when the branch changes or the last answer is older than refresh_sec; a repository that is not on
GitHub, or a branch without a pull request, reports none.
Settings: binary (default "gh"), refresh_sec (default 60).
"""

import json
import time

from editor.plugin_api import PullRequest

FIELDS = 'number,title,state,url,isDraft,baseRefName,headRefName,reviewDecision,statusCheckRollup'
PASSED = {'SUCCESS', 'NEUTRAL', 'SKIPPED'}
FAILED = {'FAILURE', 'CANCELLED', 'TIMED_OUT', 'ACTION_REQUIRED', 'ERROR', 'STARTUP_FAILURE'}

_asked: dict[str, tuple[str, float]] = {}  # worktree -> (branch, when)


def _gh(api):
    return api.which(api.settings.get('binary', 'gh'))


def check(api):
    gh = _gh(api)
    if not gh:
        return f"gh not found ({api.settings.get('binary', 'gh')})"
    if api.run([gh, 'auth', 'status'], timeout=8).returncode != 0:
        return 'gh is not logged in (gh auth status)'
    return None


def _checks(rollup):
    if not rollup:
        return None
    # A check run has a conclusion once completed; a commit status has a state.
    results = [(item.get('conclusion') or item.get('state') or '').upper() for item in rollup]
    passed = sum(result in PASSED for result in results)
    failed = sum(result in FAILED for result in results)
    pending = len(results) - passed - failed
    parts = [f'{count} {word}' for count, word in ((passed, 'passed'), (failed, 'failed'), (pending, 'pending')) if count]
    return ', '.join(parts)


def on_git_status(event, api):
    worktree, branch = event.data['worktree'], event.data['branch']
    if not branch or branch == 'HEAD':
        return
    last = _asked.get(worktree)
    if last and last[0] == branch and time.monotonic() - last[1] < api.settings.get('refresh_sec', 60):
        return
    _asked[worktree] = (branch, time.monotonic())
    result = api.run([_gh(api), 'pr', 'view', '--json', FIELDS], cwd=event.data['folder'], timeout=8)
    if result.returncode != 0:
        # No pull request for the branch, or not a GitHub repository: nothing to show.
        api.report_worktree(worktree, None)
        return
    found = json.loads(result.stdout)
    api.report_worktree(
        worktree,
        PullRequest(
            number=found['number'],
            title=found['title'],
            state=found['state'].lower(),
            url=found['url'],
            draft=found.get('isDraft', False),
            base=found.get('baseRefName', ''),
            head=found.get('headRefName', ''),
            review=(found.get('reviewDecision') or '').replace('_', ' ').lower() or None,
            checks=_checks(found.get('statusCheckRollup')),
        ),
    )
