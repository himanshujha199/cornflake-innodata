import subprocess
import sys

import pytest

import click
import click.termui
from click._termui_impl import AFTER_BAR
from click._termui_impl import BEFORE_BAR
from click.testing import CliRunner


@click.command()
def isatty_cli():
    click.echo(f"{sys.stdin.isatty()} {sys.stdout.isatty()} {sys.stderr.isatty()}")


def test_runner_tty_attribute_default():
    assert CliRunner().tty is False
    assert CliRunner(tty=True).tty is True


def test_streams_report_tty():
    result = CliRunner(tty=True).invoke(isatty_cli)
    assert result.output == "True True True\n"


def test_default_not_tty():
    result = CliRunner().invoke(isatty_cli)
    assert result.output == "False False False\n"


def test_invoke_overrides_runner():
    assert CliRunner(tty=True).invoke(isatty_cli, tty=False).output == (
        "False False False\n"
    )
    assert CliRunner().invoke(isatty_cli, tty=True).output == "True True True\n"


def test_isolation_tty():
    runner = CliRunner()
    with runner.isolation(tty=True):
        assert sys.stdout.isatty()
        assert sys.stdin.isatty()
    with runner.isolation():
        assert not sys.stdout.isatty()


def test_progressbar_renders_with_tty():
    @click.command()
    def cli():
        with click.progressbar(range(3), label="L") as bar:
            for _ in bar:
                pass

    result = CliRunner(tty=True).invoke(cli, color=True)
    assert result.exception is None
    assert BEFORE_BAR in result.output
    assert result.output.endswith(AFTER_BAR)
    assert "#" in result.output
    assert result.output != "L\n"


def test_progressbar_without_tty_only_label():
    @click.command()
    def cli():
        with click.progressbar(range(3), label="L") as bar:
            for _ in bar:
                pass

    result = CliRunner().invoke(cli, color=True)
    assert result.output == "L\n"


def test_progressbar_autowidth_uses_forced_width():
    @click.command()
    def cli():
        with click.progressbar(
            range(3), label="L", width=0, show_percent=False, show_eta=False
        ) as bar:
            for _ in bar:
                pass

    result = CliRunner(tty=True).invoke(cli, color=True, env={"COLUMNS": "200"})
    assert result.exception is None
    expected = BEFORE_BAR + "L  [" + "#" * 75 + "]" + AFTER_BAR
    assert result.output.endswith(expected)


@click.command()
def clear_cli():
    click.clear()


def test_clear_with_tty_and_color():
    result = CliRunner(tty=True).invoke(clear_cli, color=True)
    assert result.output == "\033[2J\033[1;1H"


def test_clear_with_tty_color_stripped():
    result = CliRunner(tty=True).invoke(clear_cli)
    assert result.output == ""


def test_clear_without_tty():
    result = CliRunner().invoke(clear_cli, color=True)
    assert result.output == ""


@click.command()
@click.option("--info", default=None)
def pause_cli(info):
    click.pause(info=info)
    click.echo(repr(sys.stdin.read()))


def test_pause_with_tty_consumes_one_char():
    result = CliRunner(tty=True).invoke(pause_cli, input="ab")
    assert result.exception is None
    assert result.output == "Press any key to continue...\n'b'\n"


def test_pause_custom_info():
    result = CliRunner(tty=True).invoke(pause_cli, ["--info", "Go"], input="xyz")
    assert result.output == "Go\n'yz'\n"


def test_pause_without_tty_noop():
    result = CliRunner().invoke(pause_cli, input="ab")
    assert result.output == "'ab'\n"


def test_pager_no_subprocess(monkeypatch):
    def boom(*a, **kw):
        raise AssertionError("subprocess spawned")

    monkeypatch.setattr(subprocess, "Popen", boom)
    monkeypatch.setattr(subprocess, "call", boom)

    @click.command()
    def cli():
        click.echo_via_pager("hello")

    result = CliRunner(tty=True).invoke(cli, env={"PAGER": "less"})
    assert result.exception is None
    assert result.output == "hello\n"


@pytest.mark.parametrize(
    ("color", "expected"),
    [(False, "hi\n"), (True, click.style("hi", fg="red") + "\n")],
)
def test_pager_color_follows_color_argument(color, expected):
    @click.command()
    def cli():
        click.echo_via_pager(click.style("hi", fg="red"))

    result = CliRunner(tty=True).invoke(cli, color=color)
    assert result.output == expected


def test_raw_terminal_with_tty():
    @click.command()
    def cli():
        with click.termui.raw_terminal() as fd:
            click.echo(fd)

    result = CliRunner(tty=True).invoke(cli)
    assert result.exception is None
    assert result.output == "-1\n"
