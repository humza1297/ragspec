"""Show which RAG settings changed while Claude was working.

UserPromptSubmit records the settings files; Stop compares and tells the user.
If Claude was interrupted there is no Stop, so the next prompt reports instead.
Any Python 3 can run this: the YAML parser comes from the project's .venv.
"""

import json
import os
import re
import sys
import tempfile
from pathlib import Path

NAMES = {"rag.yaml", "rag.yml", "experiments.yaml", "experiments.yml"}
SKIP = {".git", ".venv", "node_modules", "runs", "__pycache__"}
WIDTH = 60
VERSION = 2  # change when the snapshot format changes


def load_parser():
    venv = Path(__file__).resolve().parents[2] / ".venv"
    for pattern in ("Lib/site-packages", "lib/python*/site-packages"):
        sys.path += [str(path) for path in venv.glob(pattern)]
    from ruamel.yaml import YAML

    return YAML(typ="safe", pure=True)


def as_text(value):
    if value is None:
        return "(empty)"
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, list):
        return f"[{', '.join(map(as_text, value))}]"
    if isinstance(value, str):
        looks_like_other_type = re.fullmatch(r"|[-+.\d][\d.eE+-]*|true|false|null|~", value)
        return f'"{value}"' if looks_like_other_type else value.strip().replace("\n", " / ")
    return str(value)


def flatten(value, name=""):
    """Turn nested settings into {'retrieval.top_k': '5', 'targets[0].k': '3'}."""
    if isinstance(value, dict) and value:
        items = [(f"{name}.{key}" if name else str(key), item) for key, item in value.items()]
    elif isinstance(value, list) and any(isinstance(item, (dict, list)) for item in value):
        items = [(f"{name}[{i}]", item) for i, item in enumerate(value)]
    else:
        return {name: as_text(value)} if name else {}
    return {key: text for path, item in items for key, text in flatten(item, path).items()}


def read_all(project):
    """Return {file: settings}, with None for a file that isn't valid YAML."""
    parser, found = None, {}
    for folder, folders, files in os.walk(project):
        folders[:] = [name for name in folders if name not in SKIP]
        for name in NAMES.intersection(files):
            path = Path(folder, name)
            parser = parser or load_parser()
            try:
                settings = flatten(parser.load(path.read_text(encoding="utf-8")))
            except Exception:  # noqa: BLE001 - any unreadable file is worth showing, not crashing
                settings = None
            found[path.relative_to(project).as_posix()] = settings
    return found


def shorten(old, new):
    """Keep long values readable by showing the part that differs."""
    if max(len(old), len(new)) <= WIDTH:
        return old, new
    start = max(0, len(os.path.commonprefix([old, new])) - 15)

    def cut(text):
        part = text[start : start + WIDTH]
        return ("..." if start else "") + part + ("..." if start + WIDTH < len(text) else "")

    return cut(old), cut(new)


def compare(before, after):
    lines = []
    for file in sorted(before.keys() | after.keys()):
        saved = before.get(file, {"settings": {}, "valid": True})
        old, new = saved["settings"], after.get(file, {})
        if old is None:  # it was never valid, so there is nothing to compare with
            if new:
                lines += [file, "  valid YAML again"]
            continue
        if new is None:
            if saved["valid"]:
                lines += [file, "  not valid YAML"]
            continue
        changes = [] if saved["valid"] or file not in after else ["  valid YAML again"]
        for key in dict.fromkeys([*old, *new]):
            if old.get(key) != new.get(key):
                pair = shorten(old.get(key, "(not set)"), new.get(key, "(removed)"))
                changes.append(f"  {key}: {pair[0]} -> {pair[1]}")
        if changes:
            lines += [file, *changes]
    return lines


def remember(before, current, is_new):
    """What to save: for an invalid file, keep its last valid settings.

    Without any, that is {} for a file Claude just made, or None if it was already there.
    """
    files = {}
    for file, settings in current.items():
        if settings is None:
            last_valid = before.get(file, {"settings": {} if is_new else None})["settings"]
            files[file] = {"settings": last_valid, "valid": False}
        else:
            files[file] = {"settings": settings, "valid": True}
    return files


def load_snapshot(path):
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return saved if saved.get("version") == VERSION else None


def main():
    payload = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    project = Path(os.environ.get("CLAUDE_PROJECT_DIR") or payload["cwd"])
    stopping = payload["hook_event_name"] == "Stop"
    session = re.sub(r"\W", "", payload["session_id"])
    path = Path(tempfile.gettempdir(), "ragspec-hook", f"{session}.json")
    try:
        current = read_all(project)
    except ImportError:
        if stopping:
            print(json.dumps({"systemMessage": "RAG settings summary is off. Run: uv sync"}))
        return
    saved = load_snapshot(path)
    if saved and (stopping or saved["working"]):
        changes = compare(saved["files"], current)
        if changes:
            print(json.dumps({"systemMessage": "\n".join(["RAG settings changed:", *changes])}))
    files = remember(saved["files"] if saved else {}, current, is_new=bool(saved) and stopping)
    snapshot = {"version": VERSION, "working": not stopping, "files": files}
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(snapshot), encoding="utf-8")


if __name__ == "__main__":
    main()
