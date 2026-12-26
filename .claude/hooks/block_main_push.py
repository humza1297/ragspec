"""PreToolUse hook: stop Claude pushing straight to main or master.

Reads the command Claude is about to run and denies it if a `git push` in it
would land on a protected branch, or if the destination can't be worked out.
It is a guard against mistakes, not a security boundary: a script that pushes
internally is not seen. Use GitHub branch protection for a hard guarantee.
"""

import json
import re
import shlex
import subprocess
import sys
from itertools import pairwise

PROTECTED = {"main", "master"}
REASON = (
    "Blocked: {why}. This project does not allow direct pushes to main. "
    "Create a branch (git switch -c <name>), push it (git push -u origin <name>), "
    "then open a pull request with: gh pr create"
)
SEPARATORS = set(";&|()<>\n")
SHELLS = {"bash", "sh", "zsh", "pwsh", "powershell", "cmd"}
GIT_OPTIONS_WITH_VALUE = {"-c", "--git-dir", "--work-tree", "--namespace", "--exec-path"}
PUSH_OPTIONS_WITH_VALUE = {"-o", "--push-option", "--repo", "--receive-pack", "--exec"}


class Blocked(Exception):
    pass


def strip_text_blocks(command):
    """Remove heredocs and PowerShell here-strings: they are text, not commands."""
    command = re.sub(r"@(['\"])\r?\n.*?\r?\n\1@", "TEXT", command, flags=re.DOTALL)
    return re.sub(
        r"<<-?\s*(['\"]?)(\w+)\1([^\n]*)\n.*?\n[ \t]*\2(?=\s|$)", r"\3", command, flags=re.DOTALL
    )


def split_commands(command, powershell):
    """Yield each simple command as a list of words."""
    lexer = shlex.shlex(command, posix=True, punctuation_chars=";&|()<>\n")
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    lexer.commenters = ""
    if powershell:
        lexer.escape = ""
    words = []
    for token in lexer:
        if token and set(token) <= SEPARATORS:
            if words:
                yield words
            words = []
        else:
            words.append(token)
    if words:
        yield words


def program(word):
    return re.split(r"[\\/]", word)[-1].lower().removesuffix(".exe")


def windows_path(path):
    """Git for Windows run from Python doesn't understand /d/folder."""
    match = re.match(r"^/([a-zA-Z])(/.*)?$", path)
    return f"{match[1]}:{match[2] or '/'}" if match and sys.platform == "win32" else path


def join(base, path):
    path = windows_path(path)
    return path if re.match(r"^([a-zA-Z]:|[\\/~])", path) else f"{base}/{path}"


def git_output(cwd, *args):
    try:
        result = subprocess.run(
            ["git", "-C", cwd, *args],
            check=False,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return result.stdout.strip() if result.returncode == 0 else ""


def check_push(args, cwd, branch):
    positional, options_done, skip = [], False, False
    for arg in args:
        if skip:
            skip = False
        elif options_done or not arg.startswith("-"):
            positional.append(arg)
        elif arg == "--":
            options_done = True
        elif arg in {"--all", "--mirror", "--branches"}:
            raise Blocked(f"{arg} would also push main")
        elif arg in PUSH_OPTIONS_WITH_VALUE:
            skip = True

    current = branch or git_output(cwd, "symbolic-ref", "--short", "HEAD")
    refspecs = positional[1:]
    if not refspecs:
        if not current:
            raise Blocked("I can't tell which branch this pushes")
        upstream = "" if branch else git_output(cwd, "rev-parse", "--abbrev-ref", "@{push}")
        if current in PROTECTED or upstream.partition("/")[2] in PROTECTED:
            raise Blocked("this pushes the current branch to main")
    for refspec in refspecs:
        source, colon, target = refspec.lstrip("+").partition(":")
        target = (target if colon else source).removeprefix("refs/heads/")
        if target in {"HEAD", "@"}:
            target = current
        if not target or re.search(r"[$*`%{]", target):
            raise Blocked(f"I can't tell where '{refspec}' pushes to")
        if target in PROTECTED:
            raise Blocked(f"'{refspec}' pushes to {target}")


def check(command, cwd, powershell):
    branch = None  # set once the command itself switches branch
    for words in split_commands(strip_text_blocks(command), powershell):
        while words and re.match(r"^\w+=", words[0]):
            words = words[1:]
        if not words:
            continue
        name, args = program(words[0]), words[1:]

        if name in {"cd", "pushd", "set-location"}:
            paths = [a for a in args if not a.startswith("-")]
            if paths:
                cwd, branch = join(cwd, paths[0]), None
        elif name in SHELLS:
            for flag, script in pairwise(args):
                if flag.lower() in {"-c", "-lc", "-command", "/c"}:
                    check(script, cwd, name in {"pwsh", "powershell"})
        elif name == "git":
            here = cwd
            while args and args[0].startswith("-"):
                if args[0] == "-C" and len(args) > 1:
                    here, args = join(here, args[1]), args[2:]
                else:
                    args = args[2 if args[0] in GIT_OPTIONS_WITH_VALUE else 1 :]
            if not args:
                continue
            if args[0] in {"checkout", "switch"} and "--" not in args:
                names = [a for a in args[1:] if not a.startswith("-")]
                creating = {"-b", "-B", "-c", "-C"} & set(args)
                if names and (creating or len(names) == 1):
                    branch = names[0]
            elif args[0] == "push":
                check_push(args[1:], here, branch)


def reason_to_block(payload):
    """Return why this command must not run, or None if it may."""
    command = payload.get("tool_input", {}).get("command", "")
    if "push" not in command:
        return None
    try:
        check(command, payload.get("cwd") or ".", payload.get("tool_name") == "PowerShell")
    except Blocked as error:
        return REASON.format(why=error)
    except ValueError:  # unbalanced quotes
        if re.search(r"\bgit\b[^\n]*\bpush\b", command):
            return REASON.format(why="I can't read this command well enough to see where it pushes")
    return None


def main():
    reason = reason_to_block(json.loads(sys.stdin.buffer.read().decode("utf-8")))
    if reason:
        decision = {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }
        print(json.dumps({"hookSpecificOutput": decision}))


if __name__ == "__main__":
    try:
        main()
    except Exception as error:  # noqa: BLE001 - fail closed: exit code 2 blocks the command
        print(f"block_main_push hook failed: {error!r}", file=sys.stderr)
        sys.exit(2)
