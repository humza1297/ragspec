"""The ragspec command."""

import json
import sys
from importlib.metadata import version
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console

from ragspec.show import settings_table
from ragspec.spec import load_spec
from ragspec.template import SCHEMA_FILE, json_schema, template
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
    typer.echo(f"Can't read {file}: {reason}", err=True)
    raise typer.Exit(1)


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
    spec = load_spec()
    try:
        with file.open("x", encoding="utf-8", newline="\n") as out:
            out.write(template(spec))
        schema = json.dumps(json_schema(spec), indent=2) + "\n"
        file.with_name(SCHEMA_FILE).write_text(schema, encoding="utf-8", newline="\n")
    except FileExistsError:
        typer.echo(f"{file} already exists, so nothing was changed.", err=True)
        raise typer.Exit(1) from None
    except FileNotFoundError:
        typer.echo(f"Can't create {file}: the folder {file.parent} doesn't exist.", err=True)
        raise typer.Exit(1) from None
    except OSError as error:
        typer.echo(f"Can't create {error.filename or file}: {error.strerror}.", err=True)
        raise typer.Exit(1) from None
    typer.echo(f"Created {file}, with every setting explained and set to its default.")
    typer.echo(f"Created {file.with_name(SCHEMA_FILE)}, which helps code editors explain settings.")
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
