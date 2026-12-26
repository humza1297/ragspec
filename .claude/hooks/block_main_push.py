"""PreToolUse hook: stop Claude pushing straight to main or master.

Reads the command Claude is about to run and denies it if a `git push` in it
would land on a protected branch, or if the destination can't be worked out.
It is a guard against mistakes, not a security boundary: git aliases, scripts
that push internally and text piped into a shell are not seen. Use GitHub
branch protection for a hard guarantee.
"""

import json
import os
import re
import subprocess
import sys

PROTECTED = {"main", "master"}
REASON = (
    "Blocked: {why}. This project does not allow direct pushes to main. "
    "Create a branch (git switch -c <name>), push it (git push -u origin <name>), "
    "then open a pull request with: gh pr create"
)
# Words that can come before the real command.
KEYWORDS = {
    "if",
    "then",
    "else",
    "elif",
    "do",
    "while",
    "until",
    "!",
    "time",
    "try",
    "catch",
    "finally",
    "return",
}
WRAPPERS = {
    "timeout",
    "env",
    "sudo",
    "nohup",
    "command",
    "exec",
    "nice",
    "stdbuf",
    "winpty",
    "xargs",
}
POWERSHELLS = {"pwsh", "powershell"}
SHELLS = {"bash", "sh", "zsh", "cmd"} | POWERSHELLS
EVALUATORS = {"eval", "iex", "invoke-expression"}
CHANGE_DIRECTORY = {"cd", "chdir", "sl", "set-location", "pushd", "push-location"}
GIT_OPTIONS_WITH_VALUE = {"-c", "--git-dir", "--work-tree", "--namespace", "--exec-path"}
PUSH_OPTIONS_WITH_VALUE = {"-o", "--push-option", "--repo", "--receive-pack", "--exec"}
UNKNOWN = ""
UNKNOWN_DIRECTORY = "/unknown-directory"
ENTER_SUBSHELL, LEAVE_SUBSHELL = ["("], [")"]
REPO_ROOT = "$(git rev-parse --show-toplevel)"
CURRENT_BRANCH = {
    "HEAD",
    "@",
    "$(git branch --show-current)",
    "$(git rev-parse --abbrev-ref HEAD)",
}


class Blocked(Exception):
    pass


def strip_text_blocks(command):
    """Remove heredocs and PowerShell here-strings: they are text, not commands."""
    command = re.sub(r"@(['\"])\r?\n.*?\r?\n\1@", "TEXT", command, flags=re.DOTALL)
    heredoc = r"<<-?\s*(['\"]?)(\w+)\1([^\n]*)\n.*?\n[ \t]*\2(?=\s|$)"
    return re.sub(heredoc, r"\3", command, flags=re.DOTALL)


def closing_paren(text, start, escape):
    """Index of the ')' that closes the '(' just before start, ignoring quoted ones."""
    depth, quote, i = 1, "", start
    while i < len(text):
        char = text[i]
        if char == escape and quote != "'":
            i += 1
        elif quote:
            quote = "" if char == quote else quote
        elif char in "'\"":
            quote = char
        elif char in "()":
            depth += 1 if char == "(" else -1
            if depth == 0:
                return i
        i += 1
    raise ValueError("unclosed $(")


def split_commands(text, powershell):
    """Return each simple command as a list of words, in order.

    Handles quotes, escapes, comments, redirections, line continuations and
    commands inside "$(...)". Raises ValueError if a quote is never closed.
    """
    escape = "`" if powershell else "\\"
    commands, words, word = [], [], None  # word is None between words
    skip_word = False  # the next word is a redirection target
    i = 0

    def substitution(start):
        """Read the $(...), ${...} or `...` at start; return its text and where it ends."""
        if text[start] == "`":
            begin, end = start + 1, text.index("`", start + 1)
        elif text[start + 1] == "{":
            end = text.index("}", start)
            return text[start : end + 1], end + 1
        else:
            begin, end = start + 2, closing_paren(text, start + 2, escape)
        inner = split_commands(text[begin:end], powershell)
        commands.extend(inner if powershell else [ENTER_SUBSHELL, *inner, LEAVE_SUBSHELL])
        return f"$({text[begin:end].strip()})", end + 1

    def end_word():
        nonlocal word, skip_word
        if word is not None:
            if not skip_word:
                words.append(word)
            skip_word = False
        word = None

    def end_command():
        nonlocal words, skip_word
        end_word()
        skip_word = False
        if words:
            commands.append(words)
        words = []

    while i < len(text):
        char, following = text[i], text[i + 1 : i + 2]
        i += 1
        if char == escape and following:
            if text.startswith("\r\n", i):
                i += 2
            else:
                i += 1
                if following != "\n":
                    word = (word or "") + following
        elif char == "'":
            word = word or ""
            while True:
                end = text.index("'", i)
                word += text[i:end]
                i = end + 1
                if not (powershell and text.startswith("'", i)):
                    break
                word += "'"
                i += 1
        elif char == '"':
            word = word or ""
            while True:
                if i >= len(text):
                    raise ValueError("unclosed quote")
                inner, after = text[i], text[i + 1 : i + 2]
                i += 1
                if inner == '"':
                    if not (powershell and after == '"'):
                        break
                    word += '"'
                    i += 1
                elif inner == escape and after and (powershell or after in '"\\$`\n'):
                    word += "" if after == "\n" else after
                    i += 1
                elif (inner == "$" and after and after in "({") or inner == "`":
                    value, i = substitution(i - 1)
                    word += value
                else:
                    word += inner
        elif (char == "$" and following and following in "({") or (char == "`" and not powershell):
            value, i = substitution(i - 1)
            word = (word or "") + value
        elif char in " \t\r":
            end_word()
        elif char == "#" and word is None:
            newline = text.find("\n", i)
            i = len(text) if newline < 0 else newline
        elif char in "<>" and following != "(":
            if word is not None and re.fullmatch(r"\d+|\*", word):
                word = None  # the 2 in 2>&1
            end_word()
            while text[i : i + 1] in {">", "<", "&", "|"}:
                i += 1
            skip_word = True
        elif char in ";&|()<>\n" or (char in "{}" and "{" not in (word or "")):
            end_command()
            if char in "()" and not powershell:
                commands.append(ENTER_SUBSHELL if char == "(" else LEAVE_SUBSHELL)
        else:
            word = (word or "") + char
    end_command()
    return commands


def program(word):
    return re.split(r"[\\/]", word)[-1].lower().removesuffix(".exe")


def find_program(words):
    """Drop keywords, assignments and wrappers such as `timeout 60`."""
    words = list(words)
    while words:
        name = program(words[0])
        assignment = re.match(r"^(\$[\w:]+\s*\+?=|\w+=)(.*)", words[0], re.DOTALL)
        if name in KEYWORDS:
            words = words[1:]
        elif assignment:
            runs_now = assignment[1].startswith("$") and assignment[2]
            words = [assignment[2], *words[1:]] if runs_now else words[1:]
        elif words[0].startswith("$") and words[1:2] in (["="], ["+="]):
            words = words[2:]
        elif name in WRAPPERS:
            known = {"git"} | SHELLS | EVALUATORS
            start = next((i for i, w in enumerate(words) if program(w) in known), None)
            if start is None:
                return []
            words = words[start:]
            if name == "xargs" and program(words[0]) == "git" and "push" in words:
                raise Blocked("xargs adds the push destination, so I can't see it")
        else:
            break
    return words


def shell_script(name, args):
    """The command text passed to bash -c, powershell -Command or cmd /c."""
    for i, arg in enumerate(args):
        flag = arg.lower()
        if name in POWERSHELLS and flag in {"-c", "-command"}:
            return " ".join(args[i + 1 :])
        if name == "cmd" and flag in {"/c", "/k"}:
            return " ".join(args[i + 1 :])
        if name not in POWERSHELLS | {"cmd"} and re.fullmatch(r"-[a-z]*c", flag):
            return " ".join(args[i + 1 : i + 2])
    return ""


def join(base, path):
    drive = re.match(r"^/([a-zA-Z])(/.*)?$", path)
    if drive and sys.platform == "win32":  # Git Bash writes D:/ as /d/
        path = f"{drive[1]}:{drive[2] or '/'}"
    return path if re.match(r"^([a-zA-Z]:|[\\/~])", path) else f"{base}/{path}"


def git_output(cwd, *args):
    try:
        result = subprocess.run(
            ["git", "-C", cwd, *args], check=False, capture_output=True, text=True, timeout=5
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return result.stdout.strip() if result.returncode == 0 else ""


class Checker:
    """Follows directory and branch changes through a command."""

    def __init__(self, cwd):
        self.cwd = cwd
        self.last = None  # for cd -
        self.previous = []  # for popd
        self.outer = []  # directories to return to when a (subshell) ends
        self.branches = {}  # repo -> branch the command itself switched to
        self.created = set()  # branches made with `git branch <name>`

    def repo(self, path):
        return git_output(path, "rev-parse", "--show-toplevel") or path

    def resolve(self, path):
        """Turn a directory as written in the command into a real path."""
        if path == "-":
            return self.last or UNKNOWN_DIRECTORY
        if path.startswith(REPO_ROOT):
            return self.repo(self.cwd) + path.removeprefix(REPO_ROOT)
        home = re.match(r"^(~|\$HOME|\$\{HOME\}|\$env:USERPROFILE)(?=[\\/]|$)", path)
        if home:
            return os.path.expanduser("~") + path[home.end() :]
        return join(self.cwd, path)

    def check(self, command, powershell):
        for words in split_commands(strip_text_blocks(command), powershell):
            if words is ENTER_SUBSHELL:
                self.outer.append((self.cwd, self.last, list(self.previous)))
            elif words is LEAVE_SUBSHELL:
                if self.outer:
                    self.cwd, self.last, self.previous = self.outer.pop()
            else:
                self.check_words(find_program(words), powershell)

    def check_words(self, words, powershell):
        if not words:
            return
        name, args = program(words[0]), words[1:]
        if name in CHANGE_DIRECTORY:
            paths = [a for a in args if not a.startswith("-") or a == "-"]
            target = self.resolve(paths[0] if paths else "~")
            self.previous.append(self.cwd)
            self.cwd, self.last = target, self.cwd
        elif name in {"popd", "pop-location"}:
            self.last = self.cwd
            self.cwd = self.previous.pop() if self.previous else UNKNOWN_DIRECTORY
        elif name in EVALUATORS:
            self.check(" ".join(args), powershell)
        elif name in SHELLS:
            before = self.cwd, self.last, list(self.previous)
            self.check(shell_script(name, args), name in POWERSHELLS)
            self.cwd, self.last, self.previous = before
        elif name == "git":
            self.check_git(args)

    def check_git(self, args):
        path = self.cwd
        while args and args[0].startswith("-"):
            if args[0] == "-C" and len(args) > 1:
                path, args = self.resolve(args[1]), args[2:]
            else:
                args = args[2 if args[0] in GIT_OPTIONS_WITH_VALUE else 1 :]
        if not args:
            return
        action, args = args[0], args[1:]
        names = [a for a in args if not a.startswith("-")]
        if action in {"checkout", "switch"} and "--" not in args:
            creating = any(re.fullmatch(r"-[a-zA-Z]*[bBcC]|--create|--orphan", a) for a in args)
            if "-" in args:
                self.branches[self.repo(path)] = UNKNOWN
            elif names and (creating or (len(names) == 1 and self.is_branch(path, names[0]))):
                self.branches[self.repo(path)] = names[0]
        elif action == "branch" and names and {"-m", "-M", "--move"} & set(args):
            self.branches[self.repo(path)] = names[-1]
        elif action == "branch" and names and len(names) == len(args):
            self.created.add(names[0])
        elif action == "push":
            self.check_push(path, args)

    def is_branch(self, path, name):
        """Tell `git checkout topic` from `git checkout README.md`."""
        refs = (f"refs/heads/{name}", f"refs/remotes/origin/{name}")
        return name in PROTECTED | self.created or any(
            git_output(path, "rev-parse", "--verify", "--quiet", ref) for ref in refs
        )

    def check_push(self, path, args):
        positional, skip = [], False
        for arg in args:
            if skip:
                skip = False
            elif not arg.startswith("-"):
                positional.append(arg)
            elif arg in {"--all", "--mirror", "--branches"}:
                raise Blocked(f"{arg} would also push main")
            elif arg in PUSH_OPTIONS_WITH_VALUE:
                skip = True

        current = self.branches.get(self.repo(path))
        if current is None:
            current = git_output(path, "symbolic-ref", "--short", "HEAD")
        refspecs = positional[1:]
        if not refspecs and "--tags" not in args:
            if current == UNKNOWN:
                raise Blocked("I can't tell which branch this pushes")
            target = git_output(path, "rev-parse", "--abbrev-ref", f"{current}@{{push}}")
            if current in PROTECTED or target.partition("/")[2] in PROTECTED:
                raise Blocked("this pushes the current branch to main")
        for refspec in refspecs:
            source, colon, target = refspec.lstrip("+").partition(":")
            target = (target if colon else source).removeprefix("refs/")
            target = target.removeprefix("heads/")
            if target in CURRENT_BRANCH:
                target = current
            if not target or re.search(r"[$*%{]", target):
                raise Blocked(f"I can't tell where '{refspec}' pushes to; write the branch name")
            if target in PROTECTED:
                raise Blocked(f"'{refspec}' pushes to {target}")


def reason_to_block(payload):
    """Return why this command must not run, or None if it may."""
    command = payload.get("tool_input", {}).get("command", "")
    if "push" not in command:
        return None
    try:
        checker = Checker(payload.get("cwd") or ".")
        checker.check(command, payload.get("tool_name") == "PowerShell")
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
