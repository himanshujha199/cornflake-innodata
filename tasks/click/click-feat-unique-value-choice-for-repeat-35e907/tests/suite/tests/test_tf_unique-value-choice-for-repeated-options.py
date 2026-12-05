from __future__ import annotations

import pytest

import click
from click.core import Argument
from click.core import Command
from click.core import Option
from click.shell_completion import ShellComplete
from click.testing import CliRunner

CHOICES = ["json", "csv", "xml"]


def _words(cli, args, incomplete):
    comp = ShellComplete(cli, {}, cli.name, "_CLICK_COMPLETE")
    return [c.value for c in comp.get_completions(args, incomplete)]


def _format_cli(**choice_kwargs):
    @click.command()
    @click.option(
        "--format", "fmt", multiple=True, type=click.Choice(CHOICES, **choice_kwargs)
    )
    def cli(fmt):
        click.echo(",".join(fmt))

    return cli


def test_duplicate_option_rejected():
    result = CliRunner().invoke(
        _format_cli(unique=True), ["--format", "json", "--format", "json"]
    )
    assert result.exit_code == 2
    assert "Invalid value for '--format'" in result.output
    assert "'json' was given more than once." in result.output


def test_distinct_values_accepted():
    result = CliRunner().invoke(
        _format_cli(unique=True), ["--format", "json", "--format", "csv"]
    )
    assert result.exit_code == 0, result.output
    assert result.output == "json,csv\n"


def test_default_allows_duplicates():
    result = CliRunner().invoke(_format_cli(), ["--format", "json", "--format", "json"])
    assert result.exit_code == 0
    assert result.output == "json,json\n"
    assert click.Choice(CHOICES).unique is False


def test_bad_parameter_raised_non_standalone():
    with pytest.raises(click.BadParameter, match="'csv' was given more than once."):
        _format_cli(unique=True).main(
            ["--format", "csv", "--format", "csv"], standalone_mode=False
        )


def test_case_insensitive_duplicate():
    result = CliRunner().invoke(
        _format_cli(unique=True, case_sensitive=False),
        ["--format", "json", "--format", "JSON"],
    )
    assert result.exit_code == 2
    assert "'json' was given more than once." in result.output


def test_token_normalize_func_duplicate():
    @click.command(context_settings={"token_normalize_func": str.lower})
    @click.option(
        "--format", "fmt", multiple=True, type=click.Choice(CHOICES, unique=True)
    )
    def cli(fmt):
        click.echo(",".join(fmt))

    result = CliRunner().invoke(cli, ["--format", "JSON", "--format", "json"])
    assert result.exit_code == 2
    assert "'json' was given more than once." in result.output


def test_variadic_argument_duplicate():
    @click.command()
    @click.argument("formats", nargs=-1, type=click.Choice(CHOICES, unique=True))
    def cli(formats):
        click.echo(",".join(formats))

    result = CliRunner().invoke(cli, ["csv", "xml", "csv"])
    assert result.exit_code == 2
    assert "'csv' was given more than once." in result.output

    result = CliRunner().invoke(cli, ["csv", "xml"])
    assert result.exit_code == 0
    assert result.output == "csv,xml\n"


def test_nargs_two_argument_duplicate():
    @click.command()
    @click.argument("pair", nargs=2, type=click.Choice(CHOICES, unique=True))
    def cli(pair):
        click.echo(",".join(pair))

    result = CliRunner().invoke(cli, ["xml", "xml"])
    assert result.exit_code == 2
    assert "'xml' was given more than once." in result.output


def test_multiple_option_nargs_two_flattened():
    @click.command()
    @click.option(
        "--pair", multiple=True, nargs=2, type=click.Choice(CHOICES, unique=True)
    )
    def cli(pair):
        click.echo(repr(pair))

    result = CliRunner().invoke(cli, ["--pair", "json", "csv", "--pair", "csv", "xml"])
    assert result.exit_code == 2
    assert "'csv' was given more than once." in result.output


def test_single_value_option_unaffected():
    @click.command()
    @click.option("--format", "fmt", type=click.Choice(CHOICES, unique=True))
    def cli(fmt):
        click.echo(fmt)

    result = CliRunner().invoke(cli, ["--format", "json"])
    assert result.exit_code == 0
    assert result.output == "json\n"

    cmd = Command(
        "cli", params=[Option(["--format"], type=click.Choice(CHOICES, unique=True))]
    )
    assert _words(cmd, ["--format", "json", "--format"], "") == CHOICES


def test_envvar_duplicate():
    @click.command()
    @click.option(
        "--format",
        "fmt",
        multiple=True,
        envvar="FMT_VAR",
        type=click.Choice(CHOICES, unique=True),
    )
    def cli(fmt):
        click.echo(",".join(fmt))

    result = CliRunner().invoke(cli, [], env={"FMT_VAR": "json json"})
    assert result.exit_code == 2
    assert "'json' was given more than once." in result.output

    result = CliRunner().invoke(cli, [], env={"FMT_VAR": "json csv"})
    assert result.exit_code == 0
    assert result.output == "json,csv\n"


def test_default_map_duplicate():
    result = CliRunner().invoke(
        _format_cli(unique=True), [], default_map={"fmt": ["xml", "xml"]}
    )
    assert result.exit_code == 2
    assert "'xml' was given more than once." in result.output


def test_info_dict():
    info = click.Choice(["a", "b"], unique=True).to_info_dict()
    assert info["unique"] is True
    assert info["choices"] == ("a", "b")
    assert info["case_sensitive"] is True
    assert click.Choice(["a"], unique=True).unique is True
    assert "unique" not in click.Choice(["a"]).to_info_dict()


def test_completion_option_excludes_given():
    cli = Command(
        "cli",
        params=[
            Option(["--format"], multiple=True, type=click.Choice(CHOICES, unique=True))
        ],
    )
    assert _words(cli, ["--format", "json", "--format"], "") == ["csv", "xml"]
    assert _words(cli, ["--format", "json", "--format", "xml", "--format"], "") == [
        "csv"
    ]


def test_completion_case_insensitive_excludes_given():
    cli = Command(
        "cli",
        params=[
            Option(
                ["--format"],
                multiple=True,
                type=click.Choice(CHOICES, unique=True, case_sensitive=False),
            )
        ],
    )
    assert _words(cli, ["--format", "JSON", "--format"], "") == ["csv", "xml"]


def test_completion_argument_excludes_given():
    cli = Command(
        "cli",
        params=[
            Argument(["formats"], nargs=-1, type=click.Choice(CHOICES, unique=True))
        ],
    )
    assert _words(cli, ["json"], "") == ["csv", "xml"]
    assert _words(cli, ["json", "csv"], "") == ["xml"]


def test_completion_without_unique_keeps_all():
    cli = Command(
        "cli",
        params=[
            Option(["--format"], multiple=True, type=click.Choice(CHOICES)),
        ],
    )
    assert _words(cli, ["--format", "json", "--format"], "") == CHOICES
    arg_cli = Command(
        "cli", params=[Argument(["formats"], nargs=-1, type=click.Choice(CHOICES))]
    )
    assert _words(arg_cli, ["json"], "") == CHOICES
