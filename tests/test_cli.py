from __future__ import annotations

from apisentinel import __version__
from apisentinel.cli import main
from click.testing import CliRunner


def test_cli_version():
    runner = CliRunner()
    r = runner.invoke(main, ["--version"])
    assert r.exit_code == 0
    assert __version__ in r.output


def test_run_rejects_missing_config(tmp_path):
    runner = CliRunner()
    missing = tmp_path / "nope.json"
    r = runner.invoke(main, ["run", str(missing)])
    assert r.exit_code != 0


def test_run_rejects_empty_endpoints(tmp_path):
    path = tmp_path / "c.json"
    path.write_text(
        '{"version": 1, "defaults": {}, "endpoints": []}',
        encoding="utf-8",
    )
    runner = CliRunner()
    r = runner.invoke(main, ["run", str(path)])
    assert r.exit_code == 2
