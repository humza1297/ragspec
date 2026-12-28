"""The table behind `ragspec show`."""

from rich.table import Table
from rich.text import Text

from ragspec.spec import Spec
from ragspec.validate import printable


def settings_table(values: dict, spec: Spec, wide: bool = True) -> Table:
    """Every setting: its value now, its default and what else is allowed.

    `values` holds the settings written in the file, by full name. The rest use their default.
    A narrow table has no Try column. It puts those values under the allowed ones.
    """
    table = Table(box=None, pad_edge=False, header_style="bold", caption_justify="left")
    table.add_column("Setting", no_wrap=True)
    for title in ("Now", "Default", "Allowed", "Try") if wide else ("Now", "Default", "Allowed"):
        table.add_column(title, overflow="fold")
    changed = False
    for group_name, group in spec.groups.items():
        table.add_row()
        table.add_row(Text(group_name.upper(), style="bold cyan"))
        for name, setting in group.settings.items():
            full_name = f"{group_name}.{name}"
            value = values.get(full_name, setting.default)
            now, default = in_short(value), in_short(setting.default)
            if now == default and value != setting.default:
                now = "(your own text)"  # Both were cut to the same first words.
            now, allowed = Text(now), Text(setting.allowed)
            if value != setting.default:
                changed = True
                now.append(" *")
                now.stylize("bold yellow")
            tries = ", ".join(map(str, setting.suggestions))
            if tries and not wide:
                allowed.append(f"\ntry {tries}")
            used = spec.is_used(full_name, values)
            if not used:
                now.append(" (not used)")
                allowed.append(f"\nonly used when {setting.condition}")
            cells = [Text(name), now, Text(default), allowed]
            table.add_row(*cells, *([Text(tries)] if wide else []), style=None if used else "dim")
    if changed:
        table.caption = Text("\n* changed from default")
    return table


def in_short(value):
    """A value on one line, without anything that could change the terminal.

    Long sentences are cut. Names, which have no spaces, are always shown whole.
    """
    text = " ".join(str(value).split())
    return printable(f"{text[:15]}..." if " " in text and len(text) > 18 else text)
