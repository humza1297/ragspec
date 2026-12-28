"""Checking a rag.yaml: what is accepted, and what a beginner reads when it is not."""

import pytest

from ragspec.spec import load_spec
from ragspec.validate import check_text

SPEC = load_spec()


def errors(text):
    return check_text(text, SPEC).errors


def notes(text):
    result = check_text(text, SPEC)
    assert result.errors == []
    return result.notes


def one(name, value):
    group, setting = name.split(".")
    return errors(f"{group}:\n  {setting}: {value}\n")


VALID = """\
retrieval:
  method: hybrid_cc
  top_k: 5
  hybrid_weight: 0.7
filter:
  method: percentile
  percentile: 0.6
generation:
  model: qwen3:4b-instruct
  temperature: 0
  prompt: |
    Answer from {retrieved_contents}
    Question: {query}
targets:
  min_recall: 0.8
"""


def test_valid_file():
    result = check_text(VALID, SPEC)
    assert (result.errors, result.notes) == ([], [])


@pytest.mark.parametrize("text", ["", "# only a comment\n", "retrieval:\n"])
def test_missing_settings_use_their_defaults(text):
    result = check_text(text, SPEC)
    assert (result.errors, result.notes) == ([], [])


@pytest.mark.parametrize(
    ("name", "good", "bad"),
    [
        ("retrieval.method", ["bm25", "dense", "hybrid_rrf", "hybrid_cc"], ["other"]),
        ("retrieval.top_k", ["1", "50"], ["0", "51", "-3", "2.5", "true", "[3, 5]"]),
        ("retrieval.embedding_model", ["bge-m3"], ["5", '""', '"  "']),
        ("retrieval.bm25_tokenizer", ["porter_stemmer", "space", "gpt2"], ["ko_kiwi"]),
        ("retrieval.rrf_k", ["1", "1000"], ["0", "1001"]),
        ("retrieval.hybrid_weight", ["0", "0.0", "1", "1.0"], ["-0.01", "1.01", ".nan", ".inf"]),
        ("retrieval.hybrid_normalize", ["mm", "tmm", "z", "dbsf"], ["max"]),
        ("filter.method", ["none", "similarity_threshold", "percentile"], ["false"]),
        ("filter.threshold", ["0", "1"], ["-0.01", "1.01"]),
        ("filter.percentile", ["0.01", "1"], ["0", "1.01"]),
        ("generation.model", ["llama3.2:3b"], ["{a: 1}"]),
        ("generation.temperature", ["0", "2"], ["-0.1", "2.1"]),
        ("generation.max_tokens", ["1", "8192"], ["0", "8193"]),
        (
            "generation.prompt",
            ['"{query} {retrieved_contents}"', '"{{x}} {query} {retrieved_contents}"'],
            [
                '"{query:>9} {retrieved_contents}"',
                '"{query}"',
                '"{retrieved_contents}"',
                '"{{query}} {retrieved_contents}"',
            ],
        ),
        ("targets.min_recall", ["0", "1"], ["-0.1", "1.1"]),
        ("targets.min_precision", ["0", "1"], ["-0.1", "1.1"]),
    ],
)
def test_limits(name, good, bad):
    for value in good:
        assert one(name, value) == [], value
    for value in bad:
        (error,) = one(name, value)
        assert error.startswith(name), value


@pytest.mark.parametrize(
    ("name", "value", "message"),
    [
        (
            "retrieval.top_k",
            "-3",
            "retrieval.top_k must be a whole number from 1 to 50, but got -3.",
        ),
        (
            "retrieval.top_k",
            '"5"',
            (
                'retrieval.top_k must be a whole number from 1 to 50, but got the text "5". '
                "Remove the quotes."
            ),
        ),
        (
            "retrieval.top_k",
            "[3, 5]",
            (
                "retrieval.top_k must be a whole number from 1 to 50, but got a list. "
                "Use one value here."
            ),
        ),
        (
            "retrieval.top_k",
            "",
            (
                "retrieval.top_k has no value. It must be a whole number from 1 to 50. "
                "To use the default (5), delete the line."
            ),
        ),
        (
            "retrieval.method",
            "PM25",
            (
                "retrieval.method must be one of bm25 | dense | hybrid_rrf | hybrid_cc, "
                'but got "PM25". Did you mean bm25?'
            ),
        ),
        (
            "generation.prompt",
            '"Answer {query}"',
            (
                "generation.prompt must be text containing {query} and {retrieved_contents}, "
                "but {retrieved_contents} is missing."
            ),
        ),
        (
            "generation.prompt",
            '"{query} {retrieved_contents} {name}"',
            (
                "generation.prompt must be text containing {query} and {retrieved_contents}, "
                "but it also contains {name}. To show plain braces, double them: {{ and }}."
            ),
        ),
        (
            "generation.prompt",
            '"{query} {retrieved_contents} {"',
            (
                "generation.prompt must be text containing {query} and {retrieved_contents}, "
                "but it has a single { or }. To show plain braces, double them: {{ and }}."
            ),
        ),
    ],
)
def test_messages(name, value, message):
    assert one(name, value) == [message]


@pytest.mark.parametrize(
    ("text", "message"),
    [
        (
            "retrieval:\n  topk: 5\n",
            "retrieval.topk isn't a setting. Did you mean retrieval.top_k?",
        ),
        (
            "retreival:\n  top_k: 5\n",
            "retreival isn't a group of settings. Did you mean retrieval?",
        ),
        ("top_k: 5\n", "top_k is in the wrong place. Put it under retrieval."),
        ("method: bm25\n", "method is in the wrong place. Put it under retrieval or filter."),
        (
            "generation:\n  top_k: 5\n",
            "generation.top_k is in the wrong place. Put top_k under retrieval.",
        ),
        (
            "retrieval.top_k: 5\n",
            "retrieval.top_k is in the wrong place. Put top_k under retrieval.",
        ),
        (
            "banana: 1\n",
            (
                "banana isn't a group of settings. The groups are: "
                "retrieval, filter, generation, targets."
            ),
        ),
        (
            "filter:\n  banana: 1\n",
            (
                "filter.banana isn't a setting. The settings in filter are: "
                "method, threshold, percentile."
            ),
        ),
        ("retrieval: 5\n", "retrieval must be a group of settings, but got 5."),
        ("- a\n", "The file must contain groups of settings, but got a list."),
    ],
)
def test_wrong_names_and_places(text, message):
    assert errors(text) == [message]


def test_every_problem_is_reported_at_once():
    assert len(errors("retrieval:\n  top_k: -3\n  topk: 5\nfilter:\n  threshold: 9\n")) == 3


@pytest.mark.parametrize(
    ("text", "start"),
    [
        ("retrieval:\n  top_k: 5\n  top_k: 6\n", 'Line 3: "top_k" is written twice'),
        ("retrieval:\n  top_k: [3\n", "Line "),
        ("retrieval: !custom\n  top_k: 5\n", "Line 1: tags such as !custom aren't allowed"),
        ("retrieval:\n\ttop_k: 5\n", "Line 2: there is a tab here. Use spaces"),
        ("retrieval:\n  top_k: 5\n temp: 3\n", "Line 3: there is a typing mistake here or just"),
        ("a: 1\n---\nb: 2\n", "Line "),
        ("x: 2026-99-99\n", "The file isn't valid YAML"),
    ],
)
def test_files_that_are_not_plain_yaml(text, start):
    (error,) = errors(text)
    assert error.startswith(start)
    assert "http" not in error


def test_unused_setting_is_a_note_not_an_error():
    assert notes("retrieval:\n  method: bm25\n  hybrid_weight: 0.7\n") == [
        (
            "retrieval.hybrid_weight has no effect right now. "
            "It is only used when retrieval.method is hybrid_cc."
        )
    ]


def test_unused_is_judged_against_the_default_method_when_none_is_written():
    assert len(notes("retrieval:\n  rrf_k: 10\n")) == 1


def test_unused_setting_left_at_its_default_is_not_mentioned():
    assert notes("retrieval:\n  method: bm25\n  hybrid_weight: 0.5\n") == []


def test_embedding_model_is_used_by_meaning_search_or_the_similarity_filter():
    model = "  embedding_model: bge-m3\n"
    assert notes("retrieval:\n  method: dense\n" + model) == []
    assert notes("retrieval:\n" + model + "filter:\n  method: similarity_threshold\n") == []
    assert notes("retrieval:\n" + model) == [
        (
            "retrieval.embedding_model has no effect right now. It is only used when "
            "retrieval.method is dense, hybrid_rrf or hybrid_cc, "
            "or filter.method is similarity_threshold."
        )
    ]


def test_no_guess_about_unused_settings_when_the_method_is_wrong():
    result = check_text("retrieval:\n  method: hybrid\n  hybrid_weight: 0.7\n", SPEC)
    assert len(result.errors) == 1
    assert result.notes == []


def test_unused_setting_with_a_bad_value_is_still_an_error():
    assert len(errors("retrieval:\n  method: bm25\n  hybrid_weight: 7\n")) == 1


@pytest.mark.parametrize(
    "text",
    [
        "retrieval:\n  methd: hybrid_cc\n  hybrid_weight: 0.7\n",
        "retreival:\n  method: hybrid_cc\nretrieval:\n  hybrid_weight: 0.7\n",
    ],
)
def test_no_guess_about_unused_settings_when_a_name_is_wrong(text):
    result = check_text(text, SPEC)
    assert len(result.errors) == 1
    assert result.notes == []


@pytest.mark.parametrize("value", ['"500"', '"2.5"'])
def test_removing_quotes_is_only_suggested_when_it_would_help(value):
    assert "quotes" not in one("retrieval.top_k", value)[0]


@pytest.mark.parametrize(
    "text", ["retrieval:\n  top_k:5\n", "retrieval:\n  top_k:5\n  method: dense\n"]
)
def test_missing_space_after_a_colon(text):
    (error,) = errors(text)
    assert "space after" in error


@pytest.mark.parametrize(
    "value",
    [
        "!!int ''",
        "!!float ''",
        "!!bool abc",
        "{[[a]]: 1}",
        "0x" + "f" * 5000,
        "!!python/object/apply:os.getcwd []",
    ],
)
def test_odd_yaml_is_explained_not_a_crash(value):
    (error,) = one("retrieval.top_k", value)
    assert len(error) < 300


def test_control_characters_are_not_sent_to_the_terminal():
    for text in ('retrieval:\n  method: "\\e[31m\\n"\n', '"\\e[31m": 1\n'):
        (error,) = errors(text)
        assert error.isprintable()


@pytest.mark.parametrize(
    "text",
    [
        "retrieval: 0x" + "f" * 5000,
        "retrieval: [0x" + "f" * 5000 + "]",
        "0x" + "f" * 5000 + ": 1",
        "[0x" + "f" * 5000 + "]: 1",
        "retrieval:\n  0x" + "f" * 5000 + ": 1",
    ],
)
def test_huge_numbers_anywhere_are_explained(text):
    (error,) = errors(text)
    assert len(error) < 300


def test_group_written_as_a_list():
    assert errors("retrieval:\n  - top_k: 5\n") == [
        (
            "retrieval must be a group of settings, but got a list. "
            "Remove the dash before each setting."
        )
    ]


def test_no_guess_about_unused_settings_when_a_group_is_broken():
    result = check_text(
        "retrieval:\n  embedding_model: bge-m3\nfilter: similarity_threshold\n", SPEC
    )
    assert len(result.errors) == 1
    assert result.notes == []
