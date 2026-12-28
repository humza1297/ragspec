"""`ragspec init` writes a file that explains itself, and a schema that lets editors help."""

import pytest
from jsonschema import Draft7Validator
from ruamel.yaml import YAML

from ragspec.spec import Spec, load_spec
from ragspec.template import json_schema, template
from ragspec.validate import check_text

SPEC = load_spec()


def load(text):
    return YAML(typ="safe", pure=True).load(text)


def test_template_holds_every_default_and_passes_check():
    result = check_text(template(SPEC), SPEC)
    assert (result.errors, result.notes) == ([], [])
    assert result.values == {name: setting.default for name, setting in SPEC.settings.items()}


def test_every_setting_is_explained_above_its_line():
    text = template(SPEC)
    for full_name, setting in SPEC.settings.items():
        group, name = full_name.split(".")
        section = text[text.index(f"\n{group}:") :]
        above = section[: section.index(f"\n  {name}:")].split("\n\n")[-1]
        words = " ".join(above.replace("#", " ").split())
        assert " ".join(setting.description.split()) in words, full_name
        assert "Default:" in words, full_name
        for choice, meaning in (setting.choices or {}).items():
            assert f"{choice}: {meaning}" in words, full_name
        if not setting.choices:
            assert f"Allowed: {setting.allowed}" in words, full_name
        if setting.used_when:
            assert "Only used when" in words, full_name


def test_top_k_looks_as_planned():
    assert (
        "  # Allowed: a whole number from 1 to 50\n  # Default: 5\n  # Try: 3, 5, 10\n  top_k: 5\n"
    ) in template(SPEC)


def test_template_lines_fit_on_a_screen():
    prompt = SPEC.settings["generation.prompt"].default.splitlines()
    for line in template(SPEC).splitlines():
        assert len(line) <= 100 or line.strip() in prompt


@pytest.mark.parametrize("default", ["yes: no", "# x", "null", "5", "a\nb", "a\n\n", "  a\nb\n"])
def test_defaults_that_look_like_other_yaml_survive(default):
    setting = {"description": "d", "type": "text", "accepts": "any", "default": default}
    spec = Spec.model_validate({"groups": {"g": {"description": "d", "settings": {"s": setting}}}})
    assert load(template(spec)) == {"g": {"s": default}}


@pytest.mark.parametrize(
    "text",
    [
        template(SPEC),
        "",
        "retrieval:\n",
        "retrieval:\n  top_k: 50\n",
        "retrieval:\n  top_k: 51\n",
        "retrieval:\n  top_k: 0\n",
        "retrieval:\n  top_k: 2.5\n",
        "retrieval:\n  top_k: true\n",
        'retrieval:\n  top_k: "5"\n',
        "retrieval:\n  top_k:\n",
        "retrieval:\n  method: PM25\n",
        "retrieval:\n  methd: bm25\n",
        "retrival:\n  top_k: 5\n",
        "retrieval: 5\n",
        "- retrieval\n",
        "filter:\n  percentile: 0\n",
        "filter:\n  percentile: 0.1\n",
        "generation:\n  model: ' '\n",
        "generation:\n  prompt: '{query}'\n",
        "generation:\n  prompt: '{query} {retrieved_contents}'\n",
    ],
)
def test_the_editor_schema_agrees_with_check(text):
    schema = json_schema(SPEC)
    Draft7Validator.check_schema(schema)
    assert Draft7Validator(schema).is_valid(load(text)) == (not check_text(text, SPEC).errors)


def test_the_editor_schema_explains_every_setting():
    groups = json_schema(SPEC)["properties"]
    for full_name, setting in SPEC.settings.items():
        group, name = full_name.split(".")
        entry = groups[group]["properties"][name]
        assert setting.description in entry["description"]
        assert entry["default"] == setting.default


@pytest.mark.parametrize(
    "text",
    [
        "retrieval:\n  top_k: 5.0\n",
        "filter:\n  threshold: .nan\n",
        "generation:\n  prompt: '{query} {retrieved_contents} {x}'\n",
    ],
)
def test_check_is_stricter_than_the_editor_schema_here(text):
    """JSON Schema can't express these rules, so only `ragspec check` catches them."""
    assert Draft7Validator(json_schema(SPEC)).is_valid(load(text))
    assert check_text(text, SPEC).errors
