"""Writes the commented settings file, and the JSON Schema that lets editors help with it."""

import io
from textwrap import indent, wrap

from ruamel.yaml import YAML
from ruamel.yaml.scalarstring import LiteralScalarString

from ragspec.spec import Setting, Spec

SCHEMA_FILE = "rag.schema.json"
SCHEMA_MARK = "Written by ragspec init, which replaces this file. Don't edit it."

HEADER = f"""\
# yaml-language-server: $schema={SCHEMA_FILE}
# (The line above lets code editors such as VS Code explain settings as you type.)
#
# The settings of this RAG project. Change a value, then run: ragspec check
# A setting you delete goes back to its default.
"""


def template(spec: Spec) -> str:
    """A settings file with every setting at its default, explained in comments."""
    sections = [HEADER]
    for group_name, group in spec.groups.items():
        settings = [
            indent(f"{explain(setting)}\n{as_yaml(name, setting.default)}", "  ")
            for name, setting in group.settings.items()
        ]
        sections.append(f"{comment(group.description)}\n{group_name}:\n" + "\n".join(settings))
    return "\n".join(sections)


def explain(setting: Setting) -> str:
    lines = [comment(setting.description)]
    if setting.choices:
        lines.append("# Allowed:")
        lines += [comment(f"{name}: {meaning}", "  ") for name, meaning in setting.choices.items()]
    else:
        lines.append(comment(f"Allowed: {setting.allowed}"))
    several_lines = isinstance(setting.default, str) and "\n" in setting.default
    lines.append(f"# Default: {'the text below' if several_lines else setting.default}")
    if setting.suggestions:
        lines.append(comment(f"Try: {', '.join(map(str, setting.suggestions))}"))
    if setting.used_when:
        lines.append(comment(f"Only used when {setting.condition}."))
    return "\n".join(lines)


def comment(text, margin=""):
    return "\n".join(
        wrap(
            text,
            width=90,
            initial_indent=f"# {margin}",
            subsequent_indent=f"# {margin}{margin}",
            break_long_words=False,
            break_on_hyphens=False,
        )
    )


def as_yaml(name, value):
    """One 'name: value' entry, quoted only where YAML needs it."""
    if isinstance(value, str) and "\n" in value:
        value = LiteralScalarString(value)
    yaml = YAML()
    yaml.width = 10_000
    out = io.StringIO()
    yaml.dump({name: value}, out)
    return out.getvalue().removesuffix("...\n")  # YAML's optional end mark


def json_schema(spec: Spec) -> dict:
    """The rules in the form code editors understand.

    `ragspec check` is stricter: JSON Schema can't tell 5.0 from 5 or find extra {placeholders}.
    """
    groups = {
        name: {
            "description": group.description,
            "type": ["object", "null"],
            "additionalProperties": False,
            "properties": {key: describe_rule(value) for key, value in group.settings.items()},
        }
        for name, group in spec.groups.items()
    }
    return {
        "$schema": "http://json-schema.org/draft-07/schema#",
        "$comment": SCHEMA_MARK,
        "title": "RagSpec settings",
        "type": ["object", "null"],
        "additionalProperties": False,
        "properties": groups,
    }


def describe_rule(setting: Setting) -> dict:
    description = [setting.description]
    description += [f"{name}: {meaning}" for name, meaning in (setting.choices or {}).items()]
    if setting.used_when:
        description.append(f"Only used when {setting.condition}.")
    rule = {"description": "\n\n".join(description), "default": setting.default}
    if setting.suggestions:
        rule["examples"] = setting.suggestions
    if setting.type == "choice":
        return rule | {"enum": list(setting.choices)}
    if setting.type == "text":
        # Something other than spaces, plus every placeholder.
        needed = [r"\S", *(rf"\{{{name}\}}" for name in setting.contains or [])]
        return rule | {"type": "string", "allOf": [{"pattern": pattern} for pattern in needed]}
    limits = {"minimum": setting.min, "exclusiveMinimum": setting.above, "maximum": setting.max}
    return (
        rule
        | {"type": "integer" if setting.type == "whole number" else "number"}
        | {name: limit for name, limit in limits.items() if limit is not None}
    )
