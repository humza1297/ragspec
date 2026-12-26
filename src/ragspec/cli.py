"""The ragspec command."""

from importlib.metadata import version

import typer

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
    pass
