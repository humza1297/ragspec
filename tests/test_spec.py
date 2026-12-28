"""The spec file describes every setting once, and mistakes in it are caught when it loads."""

import copy

import pytest
from pydantic import ValidationError

from ragspec.spec import Setting, Spec, load_spec

SETTINGS = {
    "retrieval.method",
    "retrieval.top_k",
    "retrieval.embedding_model",
    "retrieval.bm25_tokenizer",
    "retrieval.rrf_k",
    "retrieval.hybrid_weight",
    "retrieval.hybrid_normalize",
    "filter.method",
    "filter.threshold",
    "filter.percentile",
    "generation.model",
    "generation.temperature",
    "generation.max_tokens",
    "generation.prompt",
    "targets.min_recall",
    "targets.min_precision",
}


def test_autorag_spec_has_the_planned_settings():
    spec = load_spec()
    assert spec.settings.keys() == SETTINGS
    for name, setting in spec.settings.items():
        assert setting.description, name
        assert setting.allowed, name


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("retrieval.method", "bm25 | dense | hybrid_rrf | hybrid_cc"),
        ("retrieval.top_k", "a whole number from 1 to 50"),
        ("retrieval.hybrid_weight", "a number from 0 to 1"),
        ("filter.percentile", "a number above 0, up to 1"),
        ("generation.model", "the name of a chat model installed in Ollama"),
        ("generation.prompt", "text containing {query} and {retrieved_contents}"),
    ],
)
def test_allowed_values_in_words(name, expected):
    assert load_spec().settings[name].allowed == expected


TOP_K = {"description": "d", "type": "whole number", "min": 1, "max": 50, "default": 5}
METHOD = {"description": "d", "type": "choice", "choices": {"a": "x", "b": "y"}, "default": "a"}


def without(setting, key):
    return {name: value for name, value in setting.items() if name != key}


@pytest.mark.parametrize(
    "broken",
    [
        without(TOP_K, "description"),
        without(TOP_K, "default"),
        without(TOP_K, "max"),
        without(TOP_K, "min"),
        without(METHOD, "choices"),
        {"description": "d", "type": "text", "default": "x"},  # nothing says what is accepted
        TOP_K | {"above": 0},
        TOP_K | {"min": 60},
        TOP_K | {"default": 51},
        TOP_K | {"try": [3, 99]},
        TOP_K | {"choices": {"a": "x"}},
        TOP_K | {"maximum": 5},
        METHOD | {"default": "c"},
    ],
)
def test_a_broken_setting_is_refused(broken):
    Setting.model_validate(TOP_K)
    Setting.model_validate(METHOD)
    with pytest.raises(ValidationError):
        Setting.model_validate(broken)


@pytest.mark.parametrize("used_when", [{"g.nope": ["a"]}, {"g.method": ["c"]}, {"g.method": []}])
def test_used_when_must_point_at_a_real_setting_and_value(used_when):
    good = {
        "groups": {
            "g": {
                "description": "d",
                "settings": {"method": METHOD, "k": TOP_K | {"used_when": {"g.method": ["b"]}}},
            }
        }
    }
    Spec.model_validate(good)
    broken = copy.deepcopy(good)
    broken["groups"]["g"]["settings"]["k"]["used_when"] = used_when
    with pytest.raises(ValidationError):
        Spec.model_validate(broken)
