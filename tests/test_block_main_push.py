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


BLOCKED_BASH = [
    "if true; then git push origin main; fi",
    "timeout 60 git push origin main",
    "time git push origin main",
    "env X=1 git push origin main",
    "! git push origin main",
    "{ git push origin main; }",
    "for i in 1 2; do git push origin main; done",
    'echo "$(git push origin main 2>&1)"',
    "echo `git push origin main`",
    "git commit -m x && \\\ngit push origin main",
    "git push \\\n  origin main",
    "# don't wait\ngit push origin main\n# it's done",
    'eval "git push origin main"',
    "bash -lc 'git push origin main'",
    "echo main | xargs git push origin",
    "git checkout - && git push",
    "git branch -M main && git push",
    "git push origin main > log.txt 2>&1",
]

BLOCKED_POWERSHELL = [
    "git add -A; if ($?) { git push origin main }",
    "try { git push origin main } catch { Write-Output 'failed' }",
    "$out = git push origin main 2>&1",
    "$out=git push origin main",
    "cmd /c git push origin main",
    'cmd /c "git push origin main"',
    "powershell -NoProfile -Command git push origin main",
    "git push `\n  origin main",
    "& git push origin main",
    "& 'C:\\Program Files\\Git\\cmd\\git.exe' push origin main",
    'Write-Output "$(git push origin main)"',
]

ALLOWED_BASH = [
    "# don't push to main\ngit push origin feature",
    "git push origin feature # main",
    "git push origin fix#1",
    "if true; then git push origin feature; fi",
    "git push -u origin feature 2>&1 | tail -5",
    "git stash push -m 'main work' && git stash show stash@{0}",
]


@pytest.mark.parametrize("command", BLOCKED_BASH)
def test_blocks_wrapped_bash_pushes(command, repos):
    assert run_hook(command, repos["feature"]) == "deny"


@pytest.mark.parametrize("command", BLOCKED_POWERSHELL)
def test_blocks_wrapped_powershell_pushes(command, repos):
    assert run_hook(command, repos["feature"], "PowerShell") == "deny"


@pytest.mark.parametrize("command", ALLOWED_BASH)
def test_allows_harmless_lookalikes(command, repos):
    assert run_hook(command, repos["feature"]) == "allow"


@pytest.mark.parametrize(
    "command",
    [
        "git push origin 2>&1 | tail -5",
        "git push 2>/dev/null",
        "git checkout . && git push",
        "git checkout README.md && git push",
    ],
)
def test_still_on_main(command, repos):
    assert run_hook(command, repos["main"]) == "deny"


@pytest.mark.parametrize(
    "command", ["git push --tags", "git checkout -b topic && cd . && git push -u origin HEAD"]
)
def test_allowed_from_main(command, repos):
    assert run_hook(command, repos["main"]) == "allow"


@pytest.mark.parametrize("move", ["Push-Location", "sl", "cd"])
def test_powershell_directory_aliases(move, repos):
    command = f"{move} '{repos['main']}'; git push"
    assert run_hook(command, repos["feature"], "PowerShell") == "deny"


def test_returning_to_the_first_directory(repos):
    command = f'pushd "{repos["feature"].as_posix()}" && popd && git push'
    assert run_hook(command, repos["main"]) == "deny"


def test_blocks_branch_whose_upstream_is_main(tmp_path):
    remote, work = tmp_path / "remote.git", tmp_path / "work"
    subprocess.run(["git", "init", "-q", "--bare", str(remote)], check=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(work)], check=True)
    git(work, "config", "user.name", "t")
    git(work, "config", "user.email", "t@example.com")
    git(work, "commit", "-q", "--allow-empty", "-m", "start")
    git(work, "remote", "add", "origin", str(remote))
    git(work, "push", "-q", "-u", "origin", "main")
    git(work, "checkout", "-q", "-b", "topic", "--track", "origin/main")
    assert run_hook("git push", work) == "allow"  # git itself refuses this one by default
    git(work, "config", "push.default", "upstream")
    assert run_hook("git push", work) == "deny"
    assert run_hook("git checkout topic && git push", work) == "deny"


def test_subshell_does_not_change_the_outer_directory(repos):
    main, feature = repos["main"].as_posix(), repos["feature"].as_posix()
    assert run_hook(f'(cd "{feature}" && git status); git push', repos["main"]) == "deny"
    assert run_hook(f'(cd "{main}" && git status); git push', repos["feature"]) == "allow"
    assert run_hook(f'(cd "{main}" && git push)', repos["feature"]) == "deny"


@pytest.mark.parametrize(
    "command",
    [
        "git -C ${DIR} push origin main",
        "git -C $(pwd) push origin main",
        "git push https://${TOKEN}@github.com/a/b main",
        "git push $(git remote) main",
        "git push origin heads/main",
        "echo $(git push origin main)",
    ],
)
def test_blocks_pushes_with_unquoted_substitutions(command, repos):
    assert run_hook(command, repos["feature"]) == "deny"


@pytest.mark.parametrize(
    "command",
    [
        "git commit -m \"$(printf 'x\\n1) add push guard\\n2) tidy')\" && git push origin feature",
        'cd "$(git rev-parse --show-toplevel)" && git push',
        'git push -u origin "$(git branch --show-current)"',
    ],
)
def test_common_substitutions(command, repos):
    assert run_hook(command, repos["feature"]) == "allow"


def test_current_branch_substitution_on_main(repos):
    assert run_hook("git push origin $(git branch --show-current)", repos["main"]) == "deny"


def test_combined_create_flag(repos):
    assert run_hook("git checkout -qb topic && git push -u origin HEAD", repos["main"]) == "allow"


def test_common_ways_to_name_a_directory(repos, monkeypatch):
    main, feature = repos["main"], repos["feature"]
    (feature / "sub").mkdir(exist_ok=True)
    root = "$(git rev-parse --show-toplevel)"
    for home, expected in ((feature, "allow"), (main, "deny")):
        monkeypatch.setenv("USERPROFILE", str(home))
        monkeypatch.setenv("HOME", str(home))
        elsewhere = main if home == feature else feature
        assert run_hook("cd ~ && git push", elsewhere) == expected
        assert run_hook('cd "$HOME/." && git push', elsewhere) == expected
        assert run_hook(f'git -C "{root}" push -u origin HEAD', home) == expected
    assert run_hook(f'cd "{root}/sub" && git push', feature) == "allow"


def test_cd_dash_returns_to_the_previous_directory(repos):
    main, feature = repos["main"].as_posix(), repos["feature"].as_posix()
    assert run_hook(f'cd "{main}" && cd - && git push', feature) == "allow"
    assert run_hook(f'cd "{feature}" && cd - && git push', main) == "deny"
    assert run_hook("cd - && git push", feature) == "deny"


def test_branch_created_earlier_in_the_command(repos):
    command = "git branch topic && git checkout topic && git push -u origin HEAD"
    assert run_hook(command, repos["main"]) == "allow"


def test_directory_change_inside_a_nested_shell_stays_there(repos):
    feature = repos["feature"].as_posix()
    assert run_hook(f'bash -c "cd {feature!r} && git status"; git push', repos["main"]) == "deny"
    assert run_hook(f'x=$(cd "{feature}"; pwd); git push', repos["main"]) == "deny"


def test_powershell_parentheses_share_the_directory(repos):
    command = f"(cd '{repos['main']}'); git push"
    assert run_hook(command, repos["feature"], "PowerShell") == "deny"


def test_escaped_parenthesis_inside_a_substitution(repos):
    command = 'echo "$(echo \\) ; git push origin main)"'
    assert run_hook(command, repos["feature"]) == "deny"


def test_abbrev_ref_substitution(repos):
    command = "git push -u origin $(git rev-parse --abbrev-ref HEAD)"
    assert run_hook(command, repos["feature"]) == "allow"
    assert run_hook(command, repos["main"]) == "deny"


def test_each_git_directory_option_builds_on_the_one_before(repos):
    main, feature = repos["main"].as_posix(), repos["feature"].as_posix()
    assert run_hook(f'git -C "{main}" -C . push', feature) == "deny"
    assert run_hook(f'git -C "{feature}" -C . push', main) == "allow"


def test_push_with_another_git_directory(repos):
    git_dir = f"{repos['main'].as_posix()}/.git"
    for option in (f"--git-dir='{git_dir}'", f"--git-dir '{git_dir}'"):
        assert run_hook(f"git {option} push", repos["feature"]) == "deny"
        assert run_hook(f"git {option} log --grep push", repos["feature"]) == "allow"


def test_branch_created_in_another_repo_does_not_count(repos):
    main = repos["main"].as_posix()
    command = f'git branch t2; git -C "{main}" checkout t2; git -C "{main}" push -u origin HEAD'
    assert run_hook(command, repos["feature"]) == "deny"


@pytest.mark.parametrize("tool", ["Bash", "PowerShell"])
def test_popd_only_undoes_pushd(tool, repos):
    main, feature = repos["main"].as_posix(), repos["feature"].as_posix()
    assert run_hook(f"cd '{main}'; popd; git push", feature, tool) == "deny"
    assert run_hook(f"pushd '{main}'; cd '{feature}'; popd; git push", main, tool) == "deny"
    assert run_hook(f"pushd '{main}'; cd .; popd; git push", feature, tool) == "allow"


@pytest.mark.parametrize(
    "command",
    [
        "cd DIR | cat; git push",
        "cd DIR |& cat; git push",
        "cd DIR |\ncat\ngit push",
        "echo x | cd DIR; git push",
        "echo x |\ncd DIR\ngit push",
        "cd DIR & git push",
        "cd DIR && echo x & git push",
        "cd DIR &&\necho x & git push",
        "{ cd DIR; echo x; } | cat; git push",
        "(echo x; cd DIR) | cat; git push",
        "if true; then cd DIR; fi | cat; git push",
        "for i in 1; do cd DIR; done & git push",
        "case x in x) cd DIR;; esac | cat; git push",
    ],
)
def test_directory_change_in_a_pipeline_or_the_background_does_not_last(command, repos):
    main, feature = (f"'{repos[name].as_posix()}'" for name in ("main", "feature"))
    assert run_hook(command.replace("DIR", feature), repos["main"]) == "deny"
    assert run_hook(command.replace("DIR", main), repos["feature"]) == "allow"


@pytest.mark.parametrize(
    "command",
    [
        "cd DIR && echo x | tail -5; git push",
        "cd DIR && echo x | tail -5 && git push",
        "cd DIR; echo x & git push",
        "cd DIR || exit; git push",
        "cd DIR &> /dev/null; git push",
        "cd DIR > /dev/null 2>&1 && git push",
        "if true; then cd DIR; fi; git push",
        "cd DIR && git push 2>&1 | tail -5",
        'cmd /c "cd DIR & git push"',
        'cmd /c "(cd DIR) & git push"',
    ],
)
def test_directory_change_beside_a_pipeline_lasts(command, repos):
    main, feature = (f"'{repos[name].as_posix()}'" for name in ("main", "feature"))
    assert run_hook(command.replace("DIR", main), repos["feature"]) == "deny"
    assert run_hook(command.replace("DIR", feature), repos["main"]) == "allow"


def test_powershell_pipeline_keeps_the_directory(repos):
    command = f"cd '{repos['main']}' | Out-Null; git push"
    assert run_hook(command, repos["feature"], "PowerShell") == "deny"
