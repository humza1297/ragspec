"""`ragspec show` answers: what is this RAG using now, and what else could it use?"""

import io

import pytest
from rich.console import Console

from ragspec.show import settings_table
from ragspec.spec import load_spec
from ragspec.validate import check_text

SPEC = load_spec()


def show(text, width=200):
    result = check_text(text, SPEC)
    assert not result.errors
    console = Console(file=io.StringIO(), width=width)
    console.print(settings_table(result.values, SPEC, wide=width >= 110))
    return console.file.getvalue()


def row(output, name):
    return next(line for line in output.splitlines() if line.split()[:1] == [name])


def test_every_setting_shows_current_default_and_allowed():
    output = show("")
    for name, setting in SPEC.settings.items():
        assert name.split(".")[1] in output
        assert setting.allowed in output
    assert row(output, "top_k").split()[:3] == ["top_k", "5", "5"]
    assert "a whole number from 1 to 50" in row(output, "top_k")
    assert "3, 5, 10" in row(output, "top_k")


def test_a_changed_value_is_marked():
    output = show("retrieval:\n  top_k: 10\n")
    assert row(output, "top_k").split()[:4] == ["top_k", "10", "*", "5"]
    assert "* changed from default" in output
    assert "*" not in show("retrieval:\n  top_k: 5\n")


def test_an_unused_setting_says_when_it_would_be_used():
    output = show("retrieval:\n  rrf_k: 10\n")
    assert "10 * (not used)" in row(output, "rrf_k")
    assert "only used when retrieval.method is hybrid_rrf" in output
    used = show("retrieval:\n  method: hybrid_rrf\n")
    assert "not used" not in row(used, "rrf_k")


def test_long_text_is_shortened_to_one_line():
    line = row(show("", width=300), "prompt")
    assert line.split()[1:3] == ["Answer", "the"]
    assert "..." in line


def test_text_from_the_file_cannot_change_the_terminal():
    output = show('generation:\n  model: "[red]a[/red]\\e[31mb"\n')
    assert "[red]a[/red]" in output
    assert "\x1b" not in output


def test_a_normal_80_column_terminal_keeps_words_whole():
    output = show("retrieval:\n  method: hybrid_cc\n", width=80)
    names = [name.split(".")[1] for name in SPEC.settings]
    for word in [*names, "nomic-embed-text", "qwen3:4b-instruct", "similarity_threshold"]:
        assert word in output
    assert "try 3, 5, 10" in output
    assert len(output.splitlines()) < 75


@pytest.mark.parametrize("width", [60, 80])
def test_nothing_is_cut_off_in_a_narrow_terminal(width):
    output = show("generation:\n  model: a-very-long-model-name-from-somewhere:14b\n", width)
    squeezed = "".join(output.split())
    assert "…" not in output
    assert all(len(line) <= width for line in output.splitlines())
    assert "hybrid_normalize" in squeezed


def test_a_changed_prompt_never_looks_like_the_default():
    output = show(
        "generation:\n  prompt: Answer the question in French. {query} {retrieved_contents}\n"
    )
    assert "(your own text) *" in row(output, "prompt")
