"""The summary hook reports only what changed in RAG YAML files during a turn."""

import json
import os
import subprocess
import sys
import tempfile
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
        env={k: v for k, v in os.environ.items() if k != "CLAUDE_PROJECT_DIR"},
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


def changed(tmp_path, before, after):
    file = tmp_path / "rag.yaml"
    file.write_text(before, encoding="utf-8")
    return turn(tmp_path, lambda: file.write_text(after, encoding="utf-8"))


def test_list_of_mappings(tmp_path):
    before = "targets:\n  - name: recall\n    k: 5\n  - name: precision\n"
    message = changed(tmp_path, before, before.replace("k: 5", "k: 10"))
    assert "targets[0].k: 5 -> 10" in message


def test_long_prompt_shows_the_part_that_changed(tmp_path):
    start = "prompt: " + "Answer using only the passages. " * 5
    message = changed(tmp_path, start + "Be brief.\n", start + "Be thorough.\n")
    old, new = message.splitlines()[-1].split(" -> ")
    assert "brief" in old
    assert "thorough" in new
    assert len(message) < 250


def test_quotes_and_wrapped_values(tmp_path):
    before = "a: \"Say \\\"hi\\\" to {a}\"\nb: 'Don''t guess'\nc: [3,\n  5]\nd: one\n  two\n"
    after = before.replace("{a}", "{b}").replace("guess", "invent")
    after = after.replace("5]", "10]").replace("  two", "  three")
    message = changed(tmp_path, before, after)
    assert "Don't guess -> Don't invent" in message
    assert "c: [3, 5] -> [3, 10]" in message
    assert "d: one two -> one three" in message
    assert "{b}" in message


def test_empty_is_not_removed(tmp_path):
    message = changed(tmp_path, "prefix: x\nreranker: y\n", 'prefix: ""\nreranker:\n')
    assert 'prefix: x -> ""' in message
    assert "reranker: y -> (empty)" in message


def test_type_change_is_visible(tmp_path):
    assert 'top_k: 5 -> "5"' in changed(tmp_path, "top_k: 5\n", 'top_k: "5"\n')


def test_invalid_yaml_is_reported(tmp_path):
    message = changed(tmp_path, "top_k: 5\nmethod: bm25\n", "top_k: [5\nmethod: bm25\n")
    assert "not valid YAML" in message
    assert "removed" not in message


def test_interrupted_turn_is_reported_at_the_next_prompt(tmp_path):
    file, session = tmp_path / "rag.yaml", uuid.uuid4().hex
    file.write_text("top_k: 5\n", encoding="utf-8")
    fire("UserPromptSubmit", tmp_path, session)
    file.write_text("top_k: 10\n", encoding="utf-8")
    assert "top_k: 5 -> 10" in fire("UserPromptSubmit", tmp_path, session)
    assert fire("Stop", tmp_path, session) == ""


def test_your_own_edits_between_turns_are_not_reported(tmp_path):
    file, session = tmp_path / "rag.yaml", uuid.uuid4().hex
    file.write_text("top_k: 5\n", encoding="utf-8")
    fire("UserPromptSubmit", tmp_path, session)
    fire("Stop", tmp_path, session)
    file.write_text("top_k: 10\n", encoding="utf-8")
    assert fire("UserPromptSubmit", tmp_path, session) == ""


def test_reports_changes_when_claude_resumes_without_a_prompt(tmp_path):
    file, session = tmp_path / "rag.yaml", uuid.uuid4().hex
    file.write_text("top_k: 5\n", encoding="utf-8")
    fire("UserPromptSubmit", tmp_path, session)
    fire("Stop", tmp_path, session)
    file.write_text("top_k: 10\n", encoding="utf-8")
    assert "top_k: 5 -> 10" in fire("Stop", tmp_path, session)


def test_change_made_while_the_file_was_invalid_is_not_lost(tmp_path):
    file, session = tmp_path / "rag.yaml", uuid.uuid4().hex
    file.write_text("top_k: 5\n", encoding="utf-8")
    fire("UserPromptSubmit", tmp_path, session)
    file.write_text("top_k: [5\n", encoding="utf-8")
    assert "not valid YAML" in fire("Stop", tmp_path, session)
    assert fire("UserPromptSubmit", tmp_path, session) == ""
    assert fire("Stop", tmp_path, session) == ""  # already reported
    file.write_text("top_k: 50\n", encoding="utf-8")
    message = fire("Stop", tmp_path, session)
    assert "valid YAML again" in message
    assert "top_k: 5 -> 50" in message


def test_deleting_an_invalid_file(tmp_path):
    file, session = tmp_path / "rag.yaml", uuid.uuid4().hex
    file.write_text("top_k: 5\n", encoding="utf-8")
    fire("UserPromptSubmit", tmp_path, session)
    file.write_text("top_k: [5\n", encoding="utf-8")
    fire("Stop", tmp_path, session)
    file.unlink()
    message = fire("Stop", tmp_path, session)
    assert "top_k: 5 -> (removed)" in message
    assert "again" not in message


def test_damaged_snapshot_is_ignored(tmp_path):
    session = uuid.uuid4().hex
    (tmp_path / "rag.yaml").write_text("top_k: 5\n", encoding="utf-8")
    fire("UserPromptSubmit", tmp_path, session)
    snapshot = Path(tempfile.gettempdir(), "ragspec-hook", f"{session}.json")
    snapshot.write_text('{"working": tr', encoding="utf-8")
    assert fire("Stop", tmp_path, session) == ""
    (tmp_path / "rag.yaml").write_text("top_k: 9\n", encoding="utf-8")
    assert "top_k: 5 -> 9" in fire("Stop", tmp_path, session)


def test_fixing_a_file_that_was_never_seen_valid(tmp_path):
    message = changed(tmp_path, "top_k: [5\nmethod: bm25\n", "top_k: [5]\nmethod: bm25\n")
    assert "valid YAML again" in message
    assert "top_k" not in message


def test_new_file_that_was_invalid_at_first(tmp_path):
    file, session = tmp_path / "rag.yaml", uuid.uuid4().hex
    fire("UserPromptSubmit", tmp_path, session)
    file.write_text("top_k: [5\n", encoding="utf-8")
    fire("Stop", tmp_path, session)
    file.write_text("top_k: 5\n", encoding="utf-8")
    assert "top_k: (not set) -> 5" in fire("Stop", tmp_path, session)
