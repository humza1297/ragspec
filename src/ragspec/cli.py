"""The ragspec command."""

import sys
from importlib.metadata import version
from pathlib import Path
from typing import Annotated

import typer

from ragspec.spec import load_spec
from ragspec.validate import check_text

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
        reason = "there is no such file"
    except UnicodeDecodeError:
        reason = "it isn't a UTF-8 text file"
    except OSError as error:
        reason = "it is a folder" if file.is_dir() else error.strerror
    typer.echo(f"Can't read {file}: {reason}.", err=True)
    raise typer.Exit(1)


@app.command()
def check(
    file: Annotated[Path, typer.Argument(help="The settings file to check.")] = Path("rag.yaml"),
) -> None:
    """Explain any setting that isn't allowed. Doesn't look up model names in Ollama."""
    result = check_text(read_file(file), load_spec())
    if result.errors:
        count = len(result.errors)
        typer.echo(f"{file} has {count} problem{'s' if count > 1 else ''}:")
        for error in result.errors:
            typer.echo(f"  - {error}")
    else:
        typer.echo(f"{file} is valid.")
    for note in result.notes:
        typer.echo(f"Note: {note}")
    if result.errors:
        raise typer.Exit(1)
