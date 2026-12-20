import click
from click.testing import CliRunner

from lab.cli import is_headless, main


def test_version():
    result = CliRunner().invoke(main, ["--version"])
    assert result.exit_code == 0
    assert result.output.strip() == "lab 0.1.0"


def test_headless_from_env(monkeypatch):
    monkeypatch.setenv("LAB_NONINTERACTIVE", "1")
    ctx = click.Context(main, obj={})
    assert is_headless(ctx) is True


def test_headless_from_flag(monkeypatch):
    monkeypatch.delenv("LAB_NONINTERACTIVE", raising=False)
    assert is_headless(click.Context(main, obj={"yes": True})) is True
    assert is_headless(click.Context(main, obj={"yes": False})) is False
