"""Loads a spec file: what every setting is for, what it accepts and its default."""

from difflib import get_close_matches
from importlib.resources import files
from string import Formatter
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from ruamel.yaml import YAML

PLAIN_BRACES = "To show plain braces, double them: {{ and }}."


def in_words(items):
    """['a', 'b', 'c'] -> 'a, b or c'"""
    *first, last = items
    return f"{', '.join(first)} or {last}" if first else last


def closest(word, options):
    """The option the user probably meant, or None. Ignores capital letters."""
    by_lower = {option.lower(): option for option in options}
    found = get_close_matches(str(word).lower(), by_lower, n=1)
    return by_lower[found[0]] if found else None


def describe(value):
    """A value as a beginner would recognise it in an error message."""
    if isinstance(value, dict):
        return "a group of settings"
    if isinstance(value, list):
        return "a list"
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, str):
        return f'"{value}"' if len(value) <= 60 else f'"{value[:57]}..."'
    if isinstance(value, int) and value.bit_length() > 200:
        return "a very long number"
    if value is None:
        return "nothing"
    try:
        return str(value)
    except ValueError:  # such as a list used as a name, with a huge number inside
        return "a very long value"


def as_number(text):
    """The number a quoted value stands for, or None."""
    for kind in (int, float):
        try:
            return kind(text)
        except ValueError:
            pass
    return None


class Setting(BaseModel):
    model_config = ConfigDict(extra="forbid")

    description: str = Field(min_length=1)
    type: Literal["choice", "whole number", "number", "text"]
    default: Any
    choices: dict[str, str] | None = None
    min: float | None = None
    above: float | None = None
    max: float | None = None
    accepts: str | None = None
    contains: list[str] | None = None
    suggestions: list[Any] = Field(default=[], alias="try")
    used_when: dict[str, list[str]] = {}

    @model_validator(mode="after")
    def check_itself(self):
        limits = {
            name
            for name in ("choices", "min", "above", "max", "accepts", "contains")
            if getattr(self, name) is not None
        }
        possible = {
            "choice": [{"choices"}],
            "text": [{"accepts"}, {"contains"}],
        }.get(self.type, [{"min", "max"}, {"above", "max"}])
        if limits not in possible:
            raise ValueError(f"a {self.type} setting needs {in_words(map(str, possible))}")
        for value in [self.default, *self.suggestions]:
            if problem := self.problem(value):
                raise ValueError(f"default or try value {problem}")
        return self

    @property
    def allowed(self) -> str:
        """The allowed values in words, such as 'a whole number from 1 to 50'."""
        if self.type == "choice":
            return " | ".join(self.choices)
        if self.contains:
            return "text containing " + " and ".join(f"{{{name}}}" for name in self.contains)
        if self.type == "text":
            return self.accepts
        if self.above is not None:
            return f"a {self.type} above {self.above:g}, up to {self.max:g}"
        return f"a {self.type} from {self.min:g} to {self.max:g}"

    @property
    def condition(self) -> str:
        """When the setting matters, such as 'retrieval.method is dense or hybrid_rrf'."""
        return ", or ".join(f"{name} is {in_words(v)}" for name, v in self.used_when.items())

    def problem(self, value) -> str | None:
        """Why a value isn't allowed, worded to follow the setting's name. None if it is fine."""
        if value is None:
            default = "" if self.contains else f" ({self.default})"
            return (
                f"has no value. It must be {self.allowed}. "
                f"To use the default{default}, delete the line."
            )
        if self.type == "choice":
            ok = isinstance(value, str) and value in self.choices
        elif self.type == "text":
            ok = isinstance(value, str) and bool(value.strip())
        else:
            ok = self._number_fits(value)
        one_of = "one of " if self.type == "choice" else ""
        rule = f"must be {one_of}{self.allowed}, but"
        if ok:
            reason = self._placeholder_problem(value) if self.contains else None
            return f"{rule} {reason}" if reason else None
        return f"{rule} got {self._got(value)}"

    def _number_fits(self, value):
        kinds = int if self.type == "whole number" else (int, float)
        if isinstance(value, bool) or not isinstance(value, kinds):
            return False
        return (value > self.above if self.min is None else value >= self.min) and value <= self.max

    def _got(self, value):
        got = f"{describe(value)}."
        if isinstance(value, list):
            return f"{got} Use one value here."
        if isinstance(value, str):
            if self.type == "choice" and (guess := closest(value, self.choices)):
                return f"{got} Did you mean {guess}?"
            if self.type in ("number", "whole number") and self._number_fits(as_number(value)):
                return f"the text {got} Remove the quotes."
        return got

    def _placeholder_problem(self, text):
        try:
            found = [
                name + (f"!{conversion}" if conversion else "") + (f":{style}" if style else "")
                for _, name, style, conversion in Formatter().parse(text)
                if name is not None
            ]
        except ValueError:
            return f"it has a single {{ or }}. {PLAIN_BRACES}"
        for name in self.contains:
            if name not in found:
                return f"{{{name}}} is missing."
        for name in found:
            if name not in self.contains:
                return f"it also contains {{{name}}}. {PLAIN_BRACES}"
        return None


class Group(BaseModel):
    model_config = ConfigDict(extra="forbid")

    description: str = Field(min_length=1)
    settings: dict[str, Setting]


class Spec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    groups: dict[str, Group]

    @property
    def settings(self) -> dict[str, Setting]:
        """Every setting by its full name, such as 'retrieval.top_k'."""
        return {
            f"{group_name}.{name}": setting
            for group_name, group in self.groups.items()
            for name, setting in group.settings.items()
        }

    def is_used(self, full_name: str, values: dict[str, Any]) -> bool:
        """Whether a setting has any effect. Settings missing from `values` use their default."""
        used_when = self.settings[full_name].used_when
        return not used_when or any(
            values.get(other, self.settings[other].default) in wanted
            for other, wanted in used_when.items()
        )

    @model_validator(mode="after")
    def check_used_when(self):
        settings = self.settings
        for name, setting in settings.items():
            for other, values in setting.used_when.items():
                choices = settings[other].choices if other in settings else None
                if not values or not set(values) <= set(choices or ()):
                    raise ValueError(f"{name}: used_when has an unknown setting or value: {other}")
        return self


def load_spec() -> Spec:
    text = files("ragspec").joinpath("specs/autorag.spec.yaml").read_text(encoding="utf-8")
    return Spec.model_validate(YAML(typ="safe", pure=True).load(text))
