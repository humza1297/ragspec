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
