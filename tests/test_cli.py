import json
import os
import subprocess
import sys

import pytest
from typer.testing import CliRunner

from ragspec.cli import app


def run(*args):
    return CliRunner().invoke(app, [str(arg) for arg in args])


def test_version():
    result = run("--version")
    assert result.exit_code == 0
    assert result.output.startswith("ragspec 0.1")


def test_check_accepts_a_valid_file(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "rag.yaml").write_text("retrieval:\n  top_k: 5\n", encoding="utf-8")
    result = run("check")
    assert result.exit_code == 0
    assert result.output == "rag.yaml is valid.\n"


def test_check_explains_every_problem_and_fails(tmp_path):
    file = tmp_path / "mine.yaml"
    file.write_text("retrieval:\n  top_k: -3\n  methd: bm25\n", encoding="utf-8")
    result = run("check", file)
    assert result.exit_code == 1
    assert "2 problems" in result.output
    assert "retrieval.top_k must be a whole number from 1 to 50, but got -3." in result.output
    assert "Did you mean retrieval.method?" in result.output


def test_check_passes_with_a_note(tmp_path):
    file = tmp_path / "rag.yaml"
    file.write_text("retrieval:\n  rrf_k: 10\n", encoding="utf-8")
    result = run("check", file)
    assert result.exit_code == 0
    assert "is valid." in result.output
    assert "retrieval.rrf_k has no effect right now." in result.output


def test_check_reads_a_file_saved_by_notepad(tmp_path):
    file = tmp_path / "rag.yaml"
    file.write_text("retrieval:\r\n  top_k: 5\r\n", encoding="utf-8-sig", newline="")
    assert run("check", file).exit_code == 0


@pytest.mark.parametrize("kind", ["missing", "folder", "not text"])
def test_check_explains_a_file_it_cannot_read(tmp_path, kind):
    file = tmp_path / "rag.yaml"
    if kind == "folder":
        file.mkdir()
    elif kind == "not text":
        file.write_bytes(b"\xff\xfe\x00\x01")
    result = run("check", file)
    assert result.exit_code == 1
    assert isinstance(result.exception, SystemExit)
    assert "rag.yaml" in result.output


def test_check_survives_output_that_cannot_show_every_letter(tmp_path):
    file = tmp_path / "模型.yaml"
    file.write_text("generation:\n  temperature: سلام\n", encoding="utf-8")
    result = subprocess.run(
        [sys.executable, "-c", "from ragspec.cli import app; app()", "check", str(file)],
        check=False,
        capture_output=True,
        env=os.environ | {"PYTHONIOENCODING": "cp1252", "PYTHONUTF8": "0"},
    )
    assert result.returncode == 1
    assert b"Traceback" not in result.stderr
    assert b"generation.temperature must be a number from 0 to 2" in result.stdout


def test_init_writes_a_file_that_passes_check(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = run("init")
    assert result.exit_code == 0
    assert "rag.yaml" in result.output
    assert {file.name for file in tmp_path.iterdir()} == {"rag.yaml", "rag.schema.json"}
    assert "$schema=rag.schema.json" in (tmp_path / "rag.yaml").read_text(encoding="utf-8")
    json.loads((tmp_path / "rag.schema.json").read_text(encoding="utf-8"))
    assert run("check").output == "rag.yaml is valid.\n"


def test_init_never_replaces_a_settings_file(tmp_path):
    file = tmp_path / "rag.yaml"
    file.write_text("mine", encoding="utf-8")
    result = run("init", file)
    assert result.exit_code == 1
    assert "already exists" in result.output
    assert file.read_text(encoding="utf-8") == "mine"
    assert not (tmp_path / "rag.schema.json").exists()


def test_init_explains_a_folder_that_is_missing(tmp_path):
    result = run("init", tmp_path / "nope" / "rag.yaml")
    assert result.exit_code == 1
    assert isinstance(result.exception, SystemExit)
    assert "folder" in result.output


def test_show_lists_the_settings(tmp_path):
    file = tmp_path / "rag.yaml"
    file.write_text("retrieval:\n  top_k: 10\n", encoding="utf-8")
    result = run("show", file)
    assert result.exit_code == 0
    assert "10 *" in result.output


def test_show_explains_a_broken_file_instead(tmp_path):
    file = tmp_path / "rag.yaml"
    file.write_text("retrieval:\n  top_k: -3\n", encoding="utf-8")
    result = run("show", file)
    assert result.exit_code == 1
    assert "but got -3." in result.output
    assert "Default" not in result.output


@pytest.mark.parametrize("command", ["check", "show"])
def test_a_missing_file_points_to_init(tmp_path, command):
    result = run(command, tmp_path / "rag.yaml")
    assert result.exit_code == 1
    assert "ragspec init" in result.output


def test_init_refuses_the_name_it_needs_for_the_editor_file(tmp_path):
    result = run("init", tmp_path / "RAG.schema.json")
    assert result.exit_code == 1
    assert "another name" in result.output
    assert not list(tmp_path.iterdir())


def test_init_never_replaces_an_editor_file_it_did_not_write(tmp_path):
    (tmp_path / "rag.schema.json").write_text('{"mine": 1}', encoding="utf-8")
    result = run("init", tmp_path / "rag.yaml")
    assert result.exit_code == 1
    assert "nothing was changed" in result.output
    assert (tmp_path / "rag.schema.json").read_text(encoding="utf-8") == '{"mine": 1}'
    assert not (tmp_path / "rag.yaml").exists()


def test_init_refreshes_its_own_editor_file(tmp_path):
    assert run("init", tmp_path / "rag.yaml").exit_code == 0
    assert run("init", tmp_path / "second.yaml").exit_code == 0


def test_init_says_what_it_did_when_the_editor_file_cannot_be_written(tmp_path):
    run("init", tmp_path / "first.yaml")
    schema = tmp_path / "rag.schema.json"
    schema.chmod(0o444)
    try:
        result = run("init", tmp_path / "rag.yaml")
    finally:
        schema.chmod(0o644)
    assert result.exit_code == 0
    assert "Created" in result.output
    assert "Couldn't write" in result.output
    assert run("check", tmp_path / "rag.yaml").exit_code == 0
