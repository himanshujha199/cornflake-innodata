import json

import pytest

import click
from click.testing import CliRunner


@pytest.fixture
def runner():
    return CliRunner()


def write_json(path, data):
    path.write_text(json.dumps(data), encoding="utf-8")
    return str(path)


def make_cli():
    @click.command()
    @click.option("--name", default="default", envvar="TF_NAME")
    @click.config_option()
    @click.pass_context
    def cli(ctx, name):
        click.echo(f"{name}|{ctx.get_parameter_source('name').name}")

    return cli


def test_json_config_loaded_with_source(runner, tmp_path):
    cfg = write_json(tmp_path / "c.json", {"name": "file"})
    result = runner.invoke(make_cli(), ["--config", cfg])
    assert result.exit_code == 0, result.output
    assert result.output == "file|DEFAULT_MAP\n"


def test_commandline_beats_config(runner, tmp_path):
    cfg = write_json(tmp_path / "c.json", {"name": "file"})
    result = runner.invoke(make_cli(), ["--config", cfg, "--name", "cli"])
    assert result.output == "cli|COMMANDLINE\n"
    result = runner.invoke(make_cli(), ["--name", "cli", "--config", cfg])
    assert result.output == "cli|COMMANDLINE\n"


def test_envvar_beats_config(runner, tmp_path):
    cfg = write_json(tmp_path / "c.json", {"name": "file"})
    result = runner.invoke(make_cli(), ["--config", cfg], env={"TF_NAME": "env"})
    assert result.output == "env|ENVIRONMENT\n"


def test_no_config_uses_default(runner):
    result = runner.invoke(make_cli(), [])
    assert result.exit_code == 0
    assert result.output == "default|DEFAULT\n"


def test_toml_config(runner, tmp_path):
    pytest.importorskip("tomllib")
    p = tmp_path / "c.TOML"
    p.write_text('name = "toml"\n', encoding="utf-8")
    result = runner.invoke(make_cli(), ["--config", str(p)])
    assert result.exit_code == 0, result.output
    assert result.output == "toml|DEFAULT_MAP\n"


def test_programmatic_default_map_takes_precedence(runner, tmp_path):
    @click.command()
    @click.config_option()
    @click.option("--a")
    @click.option("--b")
    def cli(a, b):
        click.echo(f"{a} {b}")

    cfg = write_json(tmp_path / "c.json", {"a": "file", "b": "file"})
    result = runner.invoke(cli, ["--config", cfg], default_map={"a": "prog"})
    assert result.output == "prog file\n"


def test_nested_sections_feed_subcommands(runner, tmp_path):
    @click.group()
    @click.config_option()
    def cli():
        pass

    @cli.command()
    @click.option("--x")
    @click.option("--y")
    @click.pass_context
    def sub(ctx, x, y):
        click.echo(f"{x} {y} {ctx.get_parameter_source('x').name}")

    cfg = write_json(tmp_path / "c.json", {"sub": {"x": "cx", "y": "cy"}})
    result = runner.invoke(
        cli, ["--config", cfg, "sub"], default_map={"sub": {"y": "py"}}
    )
    assert result.exit_code == 0, result.output
    assert result.output == "cx py DEFAULT_MAP\n"


def test_envvar_config_path_and_commandline_override(runner, tmp_path):
    @click.command()
    @click.config_option(envvar="TF_CONFIG")
    @click.option("--name")
    def cli(name):
        click.echo(name)

    env_cfg = write_json(tmp_path / "env.json", {"name": "envfile"})
    cli_cfg = write_json(tmp_path / "cli.json", {"name": "clifile"})
    result = runner.invoke(cli, [], env={"TF_CONFIG": env_cfg})
    assert result.output == "envfile\n"
    result = runner.invoke(cli, ["--config", cli_cfg], env={"TF_CONFIG": env_cfg})
    assert result.output == "clifile\n"


def test_missing_envvar_file_errors(runner, tmp_path):
    @click.command()
    @click.config_option(envvar="TF_CONFIG")
    def cli():
        click.echo("ran")

    missing = str(tmp_path / "nope.json")
    result = runner.invoke(cli, [], env={"TF_CONFIG": missing})
    assert result.exit_code == 2
    assert "does not exist" in result.output
    assert "ran" not in result.output


def test_default_path_loaded_and_missing_default_ignored(runner, tmp_path):
    cfg = write_json(tmp_path / "d.json", {"name": "deffile"})

    @click.command()
    @click.config_option(default=cfg)
    @click.option("--name", default="plain")
    def cli(name):
        click.echo(name)

    assert runner.invoke(cli, []).output == "deffile\n"

    @click.command()
    @click.config_option(default=str(tmp_path / "missing.json"))
    @click.option("--name", default="plain")
    def cli2(name):
        click.echo(name)

    result = runner.invoke(cli2, [])
    assert result.exit_code == 0
    assert result.output == "plain\n"


def test_missing_explicit_file(runner, tmp_path):
    result = runner.invoke(make_cli(), ["--config", str(tmp_path / "gone.json")])
    assert result.exit_code == 2
    assert "gone.json" in result.output
    assert "does not exist" in result.output


def test_unknown_extension_without_loader(runner, tmp_path):
    p = tmp_path / "c.ini"
    p.write_text("name=x", encoding="utf-8")
    result = runner.invoke(make_cli(), ["--config", str(p)])
    assert result.exit_code == 2
    assert "Cannot determine how to load configuration file" in result.output
    assert "c.ini" in result.output


def test_custom_loader(runner, tmp_path):
    p = tmp_path / "c.ini"
    p.write_text("name=custom", encoding="utf-8")
    seen = []

    def loader(path):
        seen.append(path)
        with open(path, encoding="utf-8") as f:
            key, _, value = f.read().partition("=")
        return {key: value}

    @click.command()
    @click.config_option(loader=loader)
    @click.option("--name")
    def cli(name):
        click.echo(name)

    result = runner.invoke(cli, ["--config", str(p)])
    assert result.output == "custom\n"
    assert seen == [str(p)]


def test_parse_error_message(runner, tmp_path):
    p = tmp_path / "bad.json"
    p.write_text("{not json", encoding="utf-8")
    result = runner.invoke(make_cli(), ["--config", str(p)])
    assert result.exit_code == 2
    assert "Could not load configuration file" in result.output
    assert "bad.json" in result.output

    def loader(path):
        raise ValueError("boom happened")

    @click.command()
    @click.config_option(loader=loader)
    def cli():
        pass

    result = runner.invoke(cli, ["--config", str(p)])
    assert result.exit_code == 2
    assert "boom happened" in result.output


def test_non_mapping_top_level(runner, tmp_path):
    cfg = write_json(tmp_path / "list.json", [1, 2])
    result = runner.invoke(make_cli(), ["--config", cfg])
    assert result.exit_code == 2
    assert "must contain a mapping at the top level" in result.output


def test_resilient_parsing_loads_and_swallows_errors(tmp_path):
    cli = make_cli()
    cfg = write_json(tmp_path / "c.json", {"name": "file"})
    ctx = cli.make_context("cli", ["--config", cfg], resilient_parsing=True)
    assert ctx.default_map == {"name": "file"}

    ctx = cli.make_context(
        "cli", ["--config", str(tmp_path / "missing.json")], resilient_parsing=True
    )
    assert ctx.default_map is None

    bad = tmp_path / "bad.json"
    bad.write_text("{oops", encoding="utf-8")
    ctx = cli.make_context("cli", ["--config", str(bad)], resilient_parsing=True)
    assert ctx.default_map is None

    with pytest.raises(click.BadParameter):
        cli.make_context("cli", ["--config", str(bad)])


def test_not_exposed_and_help(runner):
    @click.command()
    @click.config_option()
    def cli(**kwargs):
        click.echo(repr(kwargs))

    result = runner.invoke(cli, [])
    assert result.output == "{}\n"
    result = runner.invoke(cli, ["--help"])
    assert "--config FILE" in result.output
    assert "Read default values from a configuration file." in result.output
