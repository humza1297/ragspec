"""The ragspec command."""

import json
import sys
from importlib.metadata import version
from pathlib import Path
from typing import Annotated, NoReturn

import typer
from rich.console import Console

from ragspec.show import settings_table
from ragspec.spec import load_spec
from ragspec.template import SCHEMA_FILE, SCHEMA_MARK, json_schema, template
from ragspec.validate import CheckResult, check_text

app = typer.Typer(no_args_is_help=True, help="View, check and test the settings of a RAG project.")


def print_version(show: bool) -> None:
    if show:
        typer.echo(f"ragspec {version('ragspec')}")
        raise typer.Exit


@app.callback()
def main(
    _: bool = typer.Option(
        False, "--version", callback=print_version, is_eager=True, help="Show the version."
    ),
) -> None:
    # Windows can't write every letter to a file or pipe. Show those as codes, don't crash.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="backslashreplace")


def stop(message: str) -> NoReturn:
    typer.echo(message, err=True)
    raise typer.Exit(1)


def is_our_schema(file: Path) -> bool:
    try:
        return SCHEMA_MARK in file.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False


def read_file(file: Path) -> str:
    """Read a settings file, or stop with a plain explanation."""
    try:
        return file.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        reason = "there is no such file. To create one, run: ragspec init"
    except UnicodeDecodeError:
        reason = "it isn't a UTF-8 text file."
    except OSError as error:
        reason = "it is a folder." if file.is_dir() else f"{error.strerror}."
    stop(f"Can't read {file}: {reason}")


def stop_on_errors(file: Path, result: CheckResult) -> None:
    """List what is wrong with a settings file, if anything, and stop."""
    if not result.errors:
        return
    count = len(result.errors)
    typer.echo(f"{file} has {count} problem{'s' if count > 1 else ''}:")
    for error in result.errors:
        typer.echo(f"  - {error}")
    for note in result.notes:
        typer.echo(f"Note: {note}")
    raise typer.Exit(1)


@app.command()
def init(
    file: Annotated[Path, typer.Argument(help="The settings file to create.")] = Path("rag.yaml"),
) -> None:
    """Write a settings file with every setting explained. Never replaces one you have."""
    spec, schema_file = load_spec(), file.with_name(SCHEMA_FILE)
    if file.name.lower() == SCHEMA_FILE:
        stop(f"{SCHEMA_FILE} is the file ragspec makes for code editors. Choose another name.")
    if schema_file.exists() and not is_our_schema(schema_file):
        stop(f"{schema_file} exists but wasn't made by ragspec, so nothing was changed. Rename it.")
    try:
        with file.open("x", encoding="utf-8", newline="\n") as out:
            out.write(template(spec))
    except FileExistsError:
        stop(f"{file} already exists, so nothing was changed.")
    except FileNotFoundError:
        stop(f"Can't create {file}: the folder {file.parent} doesn't exist.")
    except OSError as error:
        stop(f"Can't create {file}: {error.strerror}.")
    typer.echo(f"Created {file}, with every setting explained and set to its default.")
    try:
        schema = json.dumps(json_schema(spec), indent=2) + "\n"
        schema_file.write_text(schema, encoding="utf-8", newline="\n")
        typer.echo(f"Created {schema_file}, which helps code editors explain settings.")
    except OSError as error:
        typer.echo(
            f"Couldn't write {schema_file}: {error.strerror}. It only helps code editors, "
            f"so {file} works without it.",
            err=True,
        )
    typer.echo("Next: change a value, then run ragspec check or ragspec show.")


@app.command()
def check(
    file: Annotated[Path, typer.Argument(help="The settings file to check.")] = Path("rag.yaml"),
) -> None:
    """Explain any setting that isn't allowed. Doesn't look up model names in Ollama."""
    result = check_text(read_file(file), load_spec())
    stop_on_errors(file, result)
    typer.echo(f"{file} is valid.")
    for note in result.notes:
        typer.echo(f"Note: {note}")


@app.command()
def show(
    file: Annotated[Path, typer.Argument(help="The settings file to show.")] = Path("rag.yaml"),
) -> None:
    """Show every setting: its value now, its default and what else is allowed."""
    spec = load_spec()
    result = check_text(read_file(file), spec)
    stop_on_errors(file, result)
    console = Console()
    console.print(settings_table(result.values, spec, wide=console.width >= 110))
