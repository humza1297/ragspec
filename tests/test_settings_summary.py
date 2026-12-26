"""The summary hook reports only what changed in RAG YAML files during a turn."""

import json
import subprocess
import sys
import uuid
from pathlib import Path

HOOK = Path(__file__).parents[1] / ".claude" / "hooks" / "settings_summary.py"

RAG = """\
retrieval:
  # Allowed: whole number, 1 to 50
  top_k: 5  # a note
  method: bm25
generation:
  prompt: |
    Question: {query}
    Passages: {retrieved_contents}
"""


def fire(event, project, session):
    payload = {"hook_event_name": event, "session_id": session, "cwd": str(project)}
    result = subprocess.run(
        [sys.executable, str(HOOK)],
        check=False,
        input=json.dumps(payload).encode(),
        capture_output=True,
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)["systemMessage"] if result.stdout.strip() else ""


def turn(project, change):
    session = uuid.uuid4().hex
    assert fire("UserPromptSubmit", project, session) == ""
    change()
    return fire("Stop", project, session)


def test_reports_old_and_new_value(tmp_path):
    file = tmp_path / "rag.yaml"
    file.write_text(RAG, encoding="utf-8")
    message = turn(
        tmp_path, lambda: file.write_text(RAG.replace("top_k: 5", "top_k: 10"), encoding="utf-8")
    )
    assert "retrieval.top_k: 5 -> 10" in message
    assert "method" not in message


def test_silent_when_only_comments_change(tmp_path):
    file = tmp_path / "rag.yaml"
    file.write_text(RAG, encoding="utf-8")
    edited = RAG.replace("# a note", "# another note")
    assert turn(tmp_path, lambda: file.write_text(edited, encoding="utf-8")) == ""


def test_reports_added_removed_and_multiline(tmp_path):
    file = tmp_path / "rag.yaml"
    file.write_text(RAG, encoding="utf-8")
    edited = RAG.replace("  method: bm25\n", "  rrf_k: 60\n").replace("Question:", "Q:")
    message = turn(tmp_path, lambda: file.write_text(edited, encoding="utf-8"))
    assert "retrieval.method: bm25 -> (removed)" in message
    assert "retrieval.rrf_k: (not set) -> 60" in message
    assert "generation.prompt" in message


def test_reports_lists_and_new_files(tmp_path):
    def add():
        (tmp_path / "experiments.yaml").write_text(
            "values:\n  retrieval.top_k:\n    - 3\n    - 5\n", encoding="utf-8"
        )

    message = turn(tmp_path, add)
    assert "experiments.yaml" in message
    assert "values.retrieval.top_k: (not set) -> [3, 5]" in message


def test_silent_without_a_snapshot(tmp_path):
    (tmp_path / "rag.yaml").write_text(RAG, encoding="utf-8")
    assert fire("Stop", tmp_path, uuid.uuid4().hex) == ""
