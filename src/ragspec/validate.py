"""Checks a rag.yaml against the spec and explains problems in plain words."""

import re
from dataclasses import dataclass, field

from ruamel.yaml import YAML
from ruamel.yaml.constructor import DuplicateKeyError
from ruamel.yaml.error import MarkedYAMLError

from ragspec.spec import Spec, closest, describe, in_words


@dataclass
class CheckResult:
    """Errors must be fixed. Notes are worth knowing, but the file still works."""

    errors: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def check_text(text: str, spec: Spec) -> CheckResult:
    try:
        data = YAML(typ="safe", pure=True).load(text)
    except Exception as error:  # noqa: BLE001 - ruamel raises many kinds for odd values
        result = CheckResult(errors=[explain_yaml_error(error)])
    else:
        result = check_data(data, spec)
    result.errors = [printable(error) for error in result.errors]
    return result


def printable(text):
    """Escape control characters, so text from a file can't change the terminal."""
    return "".join(char if char.isprintable() else repr(char)[1:-1] for char in text)


def explain_yaml_error(error):
    mark = getattr(error, "problem_mark", None)
    if not isinstance(error, MarkedYAMLError) or mark is None:
        return "The file isn't valid YAML. Check the values for typing mistakes."
    if isinstance(error, DuplicateKeyError):
        name = error.problem.split('"')[1]
        return f'Line {mark.line + 1}: "{name}" is written twice. Keep only one.'
    line, problem = f"Line {mark.line + 1}:", error.problem or ""
    if "\\t" in problem:
        return f"{line} there is a tab here. Use spaces to indent."
    if tag := re.search(r"for the tag '(.+)'", problem):
        return f"{line} tags such as {tag[1]} aren't allowed. Remove it."
    return (
        f"{line} there is a typing mistake here or just above, such as wrong indentation, "
        f"no space after a colon, or a missing quote or bracket. (YAML says: {problem})"
    )


def check_data(data, spec: Spec) -> CheckResult:
    result = CheckResult()
    if data is None:
        return result
    if not isinstance(data, dict):
        result.errors.append(f"The file must contain groups of settings, but got {describe(data)}.")
        return result

    values, unsure = {}, False
    for group_name, content in with_text_names(data).items():
        if group_name not in spec.groups:
            result.errors.append(unknown_group(group_name, spec))
            unsure = True
        elif isinstance(content, dict):
            values |= {
                (group_name, name): value for name, value in with_text_names(content).items()
            }
        elif content is not None:
            hint = ""
            if isinstance(content, str) and ":" in content:
                hint = " Put a space after each colon."
            elif isinstance(content, list) and any(isinstance(item, dict) for item in content):
                hint = " Remove the dash before each setting."
            unsure = True
            result.errors.append(
                f"{group_name} must be a group of settings, but got {describe(content)}.{hint}"
            )

    settings = spec.settings
    known, wrong = {}, set()
    for (group_name, name), value in values.items():
        full_name = f"{group_name}.{name}"
        if name not in spec.groups[group_name].settings:
            result.errors.append(unknown_setting(group_name, name, spec))
            unsure = True
            continue
        known[full_name] = value
        if problem := settings[full_name].problem(value):
            wrong.add(full_name)
            result.errors.append(f"{full_name} {problem}")

    if unsure:
        return result  # What is misspelled or broken may be what decides which settings are used.

    for full_name, value in known.items():
        setting = settings[full_name]
        # A setting left at its default isn't a choice being ignored, so it needs no note.
        if full_name in wrong or value == setting.default or wrong & setting.used_when.keys():
            continue
        if setting.used_when and not any(
            known.get(other, settings[other].default) in wanted
            for other, wanted in setting.used_when.items()
        ):
            conditions = [f"{other} is {in_words(v)}" for other, v in setting.used_when.items()]
            result.notes.append(
                f"{full_name} has no effect right now. "
                f"It is only used when {', or '.join(conditions)}."
            )
    return result


def with_text_names(group):
    """YAML allows numbers and lists as names. Turn those into text that is safe to show."""
    return {
        name if isinstance(name, str) else describe(name): value for name, value in group.items()
    }


def groups_with(name, spec):
    return [group_name for group_name, group in spec.groups.items() if name in group.settings]


def unknown_group(name, spec):
    if name in spec.settings:
        group_name, setting = name.split(".")
        return f"{name} is in the wrong place. Put {setting} under {group_name}."
    if homes := groups_with(name, spec):
        return f"{name} is in the wrong place. Put it under {in_words(homes)}."
    if guess := closest(name, spec.groups):
        return f"{name} isn't a group of settings. Did you mean {guess}?"
    return f"{name} isn't a group of settings. The groups are: {', '.join(spec.groups)}."


def unknown_setting(group_name, name, spec):
    full_name = f"{group_name}.{name}"
    if homes := groups_with(name, spec):
        return f"{full_name} is in the wrong place. Put {name} under {in_words(homes)}."
    options = spec.groups[group_name].settings
    if guess := closest(name, options):
        return f"{full_name} isn't a setting. Did you mean {group_name}.{guess}?"
    return f"{full_name} isn't a setting. The settings in {group_name} are: {', '.join(options)}."
