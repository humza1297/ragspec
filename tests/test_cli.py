from typer.testing import CliRunner

from ragspec.cli import app


def test_version():
    result = CliRunner().invoke(app, ["--version"])
    assert result.exit_code == 0
    assert result.output.startswith("ragspec 0.1")
