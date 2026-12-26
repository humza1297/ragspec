"""The hook must block pushes to main or master and leave everything else alone."""

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

HOOK = Path(__file__).parents[1] / ".claude" / "hooks" / "block_main_push.py"
module_spec = importlib.util.spec_from_file_location("block_main_push", HOOK)
hook = importlib.util.module_from_spec(module_spec)
module_spec.loader.exec_module(hook)


def git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


@pytest.fixture(scope="module")
def repos(tmp_path_factory):
    """One repo on main and one on a feature branch."""
    made = {}
    for branch in ("main", "feature"):
        repo = tmp_path_factory.mktemp("repo with space") / branch
        repo.mkdir()
        git(repo, "init", "-q", "-b", branch)
        made[branch] = repo
    return made


def run_hook(command, cwd, tool="Bash"):
    payload = {"tool_name": tool, "tool_input": {"command": command}, "cwd": str(cwd)}
    return "deny" if hook.reason_to_block(payload) else "allow"


def run_process(stdin):
    return subprocess.run(
        [sys.executable, str(HOOK)], check=False, input=stdin, capture_output=True
    )


def test_real_process_denies_with_advice(repos):
    payload = {
        "tool_name": "Bash",
        "tool_input": {"command": "git push origin main"},
        "cwd": str(repos["feature"]),
    }
    result = run_process(json.dumps(payload).encode())
    assert result.returncode == 0
    output = json.loads(result.stdout)["hookSpecificOutput"]
    assert output["hookEventName"] == "PreToolUse"
    assert output["permissionDecision"] == "deny"
    assert "gh pr create" in output["permissionDecisionReason"]


def test_real_process_blocks_if_the_hook_breaks():
    assert run_process(b"not json").returncode == 2


BLOCKED_ANYWHERE = [
    "git push origin main",
    "git push origin master",
    "git push -u origin main",
    "git push --force origin main",
    "git push origin HEAD:main",
    "git push origin feature:refs/heads/main",
    "git push origin +main",
    "git push origin :main",
    "git push origin --delete main",
    "git push --all",
    "git push --all origin",
    "git push --mirror",
    "git push origin $BRANCH",
    "git push origin 'refs/heads/*'",
    "git -c user.name=x push origin main",
    "git add . && git commit -m wip && git push origin main",
    "echo start\ngit push origin main",
    "git checkout main && git push",
    'bash -c "git push origin main"',
    "GIT_TRACE=1 git push origin main",
    "git push -o ci.skip origin main",
]

ALLOWED_ON_FEATURE = [
    "git push",
    "git push origin",
    "git push -u origin feature",
    "git push origin HEAD",
    "git push origin main:feature",
    "git push origin maintenance",
    "git push origin fix/main-menu",
    "git status",
    "git pull origin main",
    'git commit -m "never git push origin main"',
    "git commit -m \"$(cat <<'EOF'\nDon't do this:\ngit push origin main\nEOF\n)\"",
    "echo 'git push origin main'",
    "gh pr create --base main",
    "git stash push",
]


@pytest.mark.parametrize("command", BLOCKED_ANYWHERE)
def test_blocks_pushes_to_main(command, repos):
    assert run_hook(command, repos["feature"]) == "deny"


@pytest.mark.parametrize("command", ALLOWED_ON_FEATURE)
def test_allows_everything_else(command, repos):
    assert run_hook(command, repos["feature"]) == "allow"


@pytest.mark.parametrize("command", ["git push", "git push origin", "git push origin HEAD"])
def test_blocks_implicit_push_while_on_main(command, repos):
    assert run_hook(command, repos["main"]) == "deny"


def test_new_branch_in_same_command_is_allowed(repos):
    assert run_hook("git checkout -b topic && git push -u origin HEAD", repos["main"]) == "allow"


def test_follows_directory_changes(repos):
    main, feature = repos["main"].as_posix(), repos["feature"].as_posix()
    assert run_hook(f'cd "{main}" && git push', repos["feature"]) == "deny"
    assert run_hook(f'git -C "{main}" push', repos["feature"]) == "deny"
    assert run_hook(f'cd "{feature}" && git push', repos["main"]) == "allow"


def test_blocks_when_branch_is_unknown(tmp_path):
    assert run_hook("git push", tmp_path) == "deny"


def test_powershell(repos):
    assert run_hook("git add .; git push origin main", repos["feature"], "PowerShell") == "deny"
    assert run_hook("git push origin feature", repos["feature"], "PowerShell") == "allow"
    message = "git commit -m @'\ngit push origin main isn't allowed\n'@"
    assert run_hook(message, repos["feature"], "PowerShell") == "allow"
    windows = f"Set-Location '{repos['main']}'; git push"
    assert run_hook(windows, repos["feature"], "PowerShell") == "deny"
