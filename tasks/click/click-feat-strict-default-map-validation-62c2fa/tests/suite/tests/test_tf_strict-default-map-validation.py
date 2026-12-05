from __future__ import annotations

import pytest

import click
from click._utils import UNSET
from click.testing import CliRunner


@pytest.fixture
def runner():
    return CliRunner()


def make_cmd(**settings):
    @click.command(context_settings=settings)
    @click.option("--port", default=80)
    @click.option("--host", default="localhost")
    def cli(port, host):
        click.echo(f"{host}:{port}")

    return cli


def make_group(**settings):
    @click.group(context_settings=settings)
    @click.option("--debug", is_flag=True)
    def cli(debug):
        pass

    @cli.command()
    @click.option("--port", default=80)
    def serve(port):
        click.echo(f"port={port}")

    @cli.command()
    def status():
        click.echo("ok")

    return cli


def test_off_by_default(runner):
    cli = make_cmd()
    result = runner.invoke(cli, [], default_map={"prot": 1})
    assert result.exit_code == 0
    assert result.output == "localhost:80\n"


def test_context_attribute_default_and_inheritance():
    cli = make_cmd()
    ctx = click.Context(cli)
    assert ctx.strict_default_map is False
    parent = click.Context(cli, strict_default_map=True)
    assert parent.strict_default_map is True
    child = click.Context(cli, parent=parent, info_name="x")
    assert child.strict_default_map is True
    child2 = click.Context(cli, parent=parent, info_name="x", strict_default_map=False)
    assert child2.strict_default_map is False


def test_unknown_key_with_suggestion(runner):
    cli = make_cmd(strict_default_map=True)
    result = runner.invoke(cli, [], default_map={"prot": 8080})
    assert result.exit_code == 2
    assert (
        "Error: Unknown key 'prot' in default map for 'cli'. Did you mean 'port'?"
        in result.output
    )


def test_unknown_key_without_suggestion(runner):
    cli = make_cmd(strict_default_map=True)
    result = runner.invoke(cli, [], default_map={"zzzzzz": 1})
    assert result.exit_code == 2
    assert "Error: Unknown key 'zzzzzz' in default map for 'cli'.\n" in result.output
    assert "Did you mean" not in result.output


def test_extra_kwarg_enables(runner):
    cli = make_cmd()
    result = runner.invoke(cli, [], default_map={"prot": 1}, strict_default_map=True)
    assert result.exit_code == 2
    assert "Unknown key 'prot'" in result.output


def test_raises_usage_error_non_standalone():
    cli = make_cmd(strict_default_map=True)
    with pytest.raises(click.UsageError) as exc_info:
        cli.main(
            [], prog_name="cli", default_map={"prot": 1}, standalone_mode=False
        )
    assert exc_info.value.format_message() == (
        "Unknown key 'prot' in default map for 'cli'. Did you mean 'port'?"
    )


def test_valid_keys_applied(runner):
    cli = make_cmd(strict_default_map=True)
    result = runner.invoke(cli, [], default_map={"port": 9000, "host": "h"})
    assert result.exit_code == 0
    assert result.output == "h:9000\n"


def test_nested_unknown_key_inherited(runner):
    cli = make_group(strict_default_map=True)
    result = runner.invoke(cli, ["serve"], default_map={"serve": {"prot": 1}})
    assert result.exit_code == 2
    assert (
        "Unknown key 'prot' in default map for 'cli serve'. Did you mean 'port'?"
        in result.output
    )


def test_group_valid_nested(runner):
    cli = make_group(strict_default_map=True)
    result = runner.invoke(
        cli, ["serve"], default_map={"debug": True, "serve": {"port": 5}}
    )
    assert result.exit_code == 0
    assert result.output == "port=5\n"


def test_group_unknown_top_level_key(runner):
    cli = make_group(strict_default_map=True)
    result = runner.invoke(cli, ["status"], default_map={"serv": {"port": 1}})
    assert result.exit_code == 2
    assert (
        "Unknown key 'serv' in default map for 'cli'. Did you mean 'serve'?"
        in result.output
    )


def test_uninvoked_subcommand_not_validated(runner):
    cli = make_group(strict_default_map=True)
    result = runner.invoke(cli, ["status"], default_map={"serve": {"bogus": 1}})
    assert result.exit_code == 0
    assert result.output == "ok\n"


def test_lazy_group_does_not_load_other_commands(runner):
    loaded = []

    class LazyGroup(click.Group):
        def list_commands(self, ctx):
            return ["a", "b"]

        def get_command(self, ctx, name):
            if name not in ("a", "b"):
                return None
            loaded.append(name)

            @click.command(name)
            @click.option("--x", default=0)
            def cmd(x):
                click.echo(f"{name}{x}")

            return cmd

    cli = LazyGroup("cli", context_settings={"strict_default_map": True})
    result = runner.invoke(cli, ["a"], default_map={"a": {"x": 3}, "b": {"bogus": 1}})
    assert result.exit_code == 0, result.output
    assert result.output == "a3\n"
    assert loaded == ["a"]


def test_non_mapping_subcommand_value(runner):
    cli = make_group(strict_default_map=True)
    result = runner.invoke(cli, ["serve"], default_map={"serve": 5})
    assert result.exit_code == 2
    assert (
        "Error: Value for subcommand 'serve' in default map for 'cli' must be a"
        " mapping." in result.output
    )


def test_non_mapping_uninvoked_subcommand_ignored(runner):
    cli = make_group(strict_default_map=True)
    result = runner.invoke(cli, ["status"], default_map={"serve": 5})
    assert result.exit_code == 0
    assert result.output == "ok\n"


def test_unset_values_ignored(runner):
    cli = make_cmd(strict_default_map=True)
    result = runner.invoke(cli, [], default_map={"prot": UNSET})
    assert result.exit_code == 0
    assert result.output == "localhost:80\n"


def test_resilient_parsing_skips():
    cli = make_cmd()
    ctx = cli.make_context(
        "cli",
        [],
        default_map={"prot": 1},
        resilient_parsing=True,
        strict_default_map=True,
    )
    assert ctx.strict_default_map is True


def test_help_not_blocked(runner):
    cli = make_cmd(strict_default_map=True)
    result = runner.invoke(cli, ["--help"], default_map={"prot": 1})
    assert result.exit_code == 0
    assert "Show this message and exit." in result.output


def test_command_collection_sources(runner):
    @click.group()
    def source():
        pass

    @source.command()
    @click.option("--port", default=1)
    def serve(port):
        click.echo(f"port={port}")

    cli = click.CommandCollection(
        "cli", sources=[source], context_settings={"strict_default_map": True}
    )
    result = runner.invoke(cli, ["serve"], default_map={"serve": {"port": 7}})
    assert result.exit_code == 0
    assert result.output == "port=7\n"

    result = runner.invoke(cli, ["serve"], default_map={"srve": {"port": 7}})
    assert result.exit_code == 2
    assert "Did you mean 'serve'?" in result.output
