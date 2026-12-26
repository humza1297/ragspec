"""Show which RAG settings changed while Claude was working.

UserPromptSubmit records the settings files; Stop compares and tells the user.
Uses only the standard library so it runs with any Python 3.
"""

import json
import os
import re
import sys
import tempfile
from pathlib import Path

NAMES = {"rag.yaml", "rag.yml", "experiments.yaml", "experiments.yml"}
SKIP = {".git", ".venv", "node_modules", "runs", "__pycache__"}


def clean(value):
    """Drop a trailing comment and surrounding quotes."""
    value = value.strip()
    if value[:1] in {"'", '"'}:
        end = value.find(value[0], 1)
        return value[1:end] if end > 0 else value
    return re.split(r"(?:^|\s)#", value, maxsplit=1)[0].strip()


def flatten(text):
    """Turn simple nested YAML into {'retrieval.top_k': '5'}."""
    settings, parents, lines, i = {}, [], text.splitlines(), 0
    while i < len(lines):
        line = lines[i]
        i += 1
        body = line.strip()
        if not body or body.startswith("#"):
            continue
        indent = len(line) - len(line.lstrip())
        if body.startswith("- ") and parents:
            key = ".".join(name for _, name in parents)
            settings.setdefault(key, []).append(clean(body[2:]))
            continue
        match = re.match(r"^([^:#]+):(?:\s+(.*))?$", body)
        if not match:
            continue
        while parents and parents[-1][0] >= indent:
            parents.pop()
        parents.append((indent, match[1].strip().strip("'\"")))
        value = clean(match[2] or "")
        if re.fullmatch(r"[|>][+-]?\d*", value):
            block = []
            while i < len(lines):
                following = lines[i]
                if following.strip() and len(following) - len(following.lstrip()) <= indent:
                    break
                block.append(following.strip())
                i += 1
            value = " / ".join(part for part in block if part)
        if value:
            settings[".".join(name for _, name in parents)] = value
    return {k: f"[{', '.join(v)}]" if isinstance(v, list) else v for k, v in settings.items()}


def read_all(project):
    found = {}
    for folder, folders, files in os.walk(project):
        folders[:] = [name for name in folders if name not in SKIP]
        for name in files:
            if name in NAMES:
                path = Path(folder, name)
                text = path.read_text(encoding="utf-8", errors="replace")
                found[path.relative_to(project).as_posix()] = flatten(text)
    return found


def short(value):
    return value if len(value) <= 60 else value[:57] + "..."


def compare(before, after):
    lines = []
    for file in sorted(before.keys() | after.keys()):
        old, new = before.get(file, {}), after.get(file, {})
        changes = [
            f"  {key}: {short(old.get(key, '(not set)'))} -> {short(new.get(key, '(removed)'))}"
            for key in dict.fromkeys([*old, *new])
            if old.get(key) != new.get(key)
        ]
        if changes:
            lines += [file, *changes]
    return lines


def main():
    payload = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    project = Path(os.environ.get("CLAUDE_PROJECT_DIR") or payload["cwd"])
    session = re.sub(r"\W", "", payload["session_id"])
    snapshot = Path(tempfile.gettempdir(), "ragspec-hook", f"{session}.json")
    current = read_all(project)
    if payload["hook_event_name"] == "Stop" and snapshot.exists():
        changes = compare(json.loads(snapshot.read_text(encoding="utf-8")), current)
        if changes:
            print(json.dumps({"systemMessage": "\n".join(["RAG settings changed:", *changes])}))
    snapshot.parent.mkdir(exist_ok=True)
    snapshot.write_text(json.dumps(current), encoding="utf-8")


if __name__ == "__main__":
    main()
