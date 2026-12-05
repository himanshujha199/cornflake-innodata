from __future__ import annotations

import pytest

import click
from click.testing import CliRunner


@pytest.fixture
def runner():
    return CliRunner()


def _conflict_cli(**json_kwargs):
    @click.command()
    @click.option("--json", is_flag=True, conflicts_with=["table"], **json_kwargs)
    @click.option("--table", is_flag=True)
    def cli(json, table):
        click.echo(f"json={json} table={table}")

    return cli


def _requires_cli(**user_kwargs):
    @click.command()
    @click.option("--password", requires=["user"])
    @click.option("--user", **user_kwargs)
    def cli(password, user):
        click.echo(f"password={password} user={user}")

    return cli


def test_option_attributes():
    opt = click.Option(["--a"], conflicts_with=["b", "c"], requires=["d"])
    assert opt.conflicts_with == ("b", "c")
    assert opt.requires == ("d",)
    plain = click.Option(["--x"])
    assert plain.conflicts_with == ()
    assert plain.requires == ()


def test_conflict_raises(runner):
    result = runner.invoke(_conflict_cli(), ["--json", "--table"])
    assert result.exit_code == 2
    assert "Option '--json' cannot be used with '--table'." in result.output


def test_conflict_each_alone_ok(runner):
    cli = _conflict_cli()
    result = runner.invoke(cli, ["--json"])
    assert result.exit_code == 0
    assert result.output == "json=True table=False\n"
    result = runner.invoke(cli, ["--table"])
    assert result.exit_code == 0
    assert result.output == "json=False table=True\n"


def test_conflict_standalone_false_raises_usage_error():
    with pytest.raises(click.UsageError, match="cannot be used with"):
        _conflict_cli().main(["--json", "--table"], standalone_mode=False)


def test_requires_missing_raises(runner):
    result = runner.invoke(_requires_cli(), ["--password", "x"])
    assert result.exit_code == 2
    assert "Option '--password' requires '--user'." in result.output


def test_requires_satisfied(runner):
    result = runner.invoke(_requires_cli(), ["--password", "x", "--user", "bob"])
    assert result.exit_code == 0
    assert result.output == "password=x user=bob\n"
    result = runner.invoke(_requires_cli(), [])
    assert result.exit_code == 0


def test_requires_default_does_not_satisfy(runner):
    result = runner.invoke(_requires_cli(default="admin"), ["--password", "x"])
    assert result.exit_code == 2
    assert "Option '--password' requires '--user'." in result.output


def test_default_does_not_trigger_conflict(runner):
    @click.command()
    @click.option("--json", is_flag=True, conflicts_with=["table"])
    @click.option("--table", default="plain")
    def cli(json, table):
        click.echo(f"{json} {table}")

    result = runner.invoke(cli, ["--json"])
    assert result.exit_code == 0
    assert result.output == "True plain\n"


def test_default_map_never_triggers(runner):
    cli = _conflict_cli()
    result = runner.invoke(cli, ["--json"], default_map={"table": True})
    assert result.exit_code == 0, result.output
    result = runner.invoke(cli, ["--table"], default_map={"json": True})
    assert result.exit_code == 0, result.output

    rcli = _requires_cli()
    result = runner.invoke(rcli, [], default_map={"password": "x"})
    assert result.exit_code == 0, result.output
    result = runner.invoke(rcli, ["--password", "x"], default_map={"user": "bob"})
    assert result.exit_code == 2
    assert "Option '--password' requires '--user'." in result.output


def test_envvar_triggers_conflict_with_hint(runner):
    cli = _conflict_cli(envvar="JSON", show_envvar=True)
    result = runner.invoke(cli, ["--table"], env={"JSON": "1"})
    assert result.exit_code == 2
    assert (
        "Option '--json' (env var: 'JSON') cannot be used with '--table'."
        in result.output
    )


def test_envvar_satisfies_requires(runner):
    cli = _requires_cli(envvar="APP_USER")
    result = runner.invoke(cli, ["--password", "x"], env={"APP_USER": "bob"})
    assert result.exit_code == 0
    assert result.output == "password=x user=bob\n"


def test_prompt_value_triggers_conflict(runner):
    @click.command()
    @click.option("--name", prompt=True, conflicts_with=["table"])
    @click.option("--table", is_flag=True)
    def cli(name, table):
        click.echo(f"{name} {table}")

    result = runner.invoke(cli, ["--table"], input="bob\n")
    assert result.exit_code == 2
    assert "Option '--name' cannot be used with '--table'." in result.output

    result = runner.invoke(cli, [], input="bob\n")
    assert result.exit_code == 0
    assert "bob False" in result.output


def test_unknown_name_raises_value_error():
    @click.command()
    @click.option("--json", is_flag=True, conflicts_with=["tabel"])
    def cli(json):
        pass

    with pytest.raises(ValueError):
        cli.get_params(click.Context(cli))

    @click.command()
    @click.option("--password", requires=["usr"])
    def cli2(password):
        pass

    with pytest.raises(ValueError):
        cli2.get_params(click.Context(cli2))


def test_help_shows_relations(runner):
    @click.command()
    @click.option("--json", is_flag=True, help="Out.", conflicts_with=["table", "csv"])
    @click.option("--table", is_flag=True)
    @click.option("--csv", is_flag=True)
    @click.option("--password", default="p", show_default=True, requires=["user"])
    @click.option("--user")
    def cli(**kwargs):
        pass

    result = runner.invoke(cli, ["--help"])
    assert result.exit_code == 0
    assert "Out.  [conflicts with --table, --csv]" in result.output
    assert "[default: p; requires --user]" in result.output


def test_help_order_after_required(runner):
    @click.command()
    @click.option("--name", required=True, conflicts_with=["table"])
    @click.option("--table", is_flag=True)
    def cli(name, table):
        pass

    result = runner.invoke(cli, ["--help"])
    assert "[required; conflicts with --table]" in result.output


def test_get_help_extra_keys():
    @click.command()
    @click.option("--json", is_flag=True, conflicts_with=["table"], requires=["user"])
    @click.option("--table", is_flag=True)
    @click.option("--user")
    @click.option("--other")
    def cli(**kwargs):
        pass

    ctx = click.Context(cli)
    json_opt = next(p for p in cli.params if p.name == "json")
    extra = json_opt.get_help_extra(ctx)
    assert extra["conflicts_with"] == ("--table",)
    assert extra["requires"] == ("--user",)
    other = next(p for p in cli.params if p.name == "other")
    other_extra = other.get_help_extra(ctx)
    assert "conflicts_with" not in other_extra
    assert "requires" not in other_extra


def test_resilient_parsing_skips_checks():
    cli = _conflict_cli()
    ctx = cli.make_context("cli", ["--json", "--table"], resilient_parsing=True)
    assert ctx.params["json"] is True
    assert ctx.params["table"] is True

    rcli = _requires_cli()
    ctx = rcli.make_context("cli", ["--password", "x"], resilient_parsing=True)
    assert ctx.params["password"] == "x"
