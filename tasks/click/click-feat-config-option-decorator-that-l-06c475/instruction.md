# Add click.config_option decorator that loads a configuration file into Context.default_map

Nearly every Click project re-implements a `--config FILE` option that reads a JSON or TOML file and feeds its contents into `Context.default_map`. Many get the details wrong: ordering relative to other parameters, precedence against environment variables, subcommand sections, and completion. Click should ship a built-in `config_option` decorator that does this with correct precedence: command line > environment variable > configuration file (default map) > parameter default.

## Requirements
- `click.config_option(*param_decls, default=None, loader=None, **kwargs)` returns a decorator (like `click.option`) that adds an option to a command. When no `param_decls` are given, the option is named `--config`. Extra keyword arguments (e.g. `envvar`) are passed to `click.option`.
- Defaults (overridable through kwargs): `is_eager=True`; `expose_value=False`, so the command callback does not receive the config value; type `click.Path(dir_okay=False)`, so the help shows the metavar `FILE` (e.g. `--config FILE`); and help text `Read default values from a configuration file.`. The `default` keyword is the option's default path. Its default is `None`, meaning no default file. The option's callback is always set internally and cannot be replaced.
- When the option has a value (from the command line, from an environment variable, or from its default path), the file is read with `loader(path)`, where `path` is the option's value as a string. The loader must return a mapping. If `loader` is `None`, the format is chosen by file extension (case-insensitive): `.toml` is parsed with the standard library `tomllib` (file opened in binary mode) and `.json` with `json` (UTF-8). If the extension is anything else and no loader was given, a `click.BadParameter` is raised (usage error, exit code 2) with the message `Cannot determine how to load configuration file '<path>'. Use a '.toml' or '.json' file, or pass a 'loader'.`. When a custom `loader` is given, it is used for every extension.
- The loaded mapping is merged into `ctx.default_map` of the command's context. If `default_map` is `None`, it becomes a dict copy of the loaded mapping. Otherwise the entries already in `default_map` take precedence over the file's entries; these include entries passed programmatically via `default_map=` to `main`, `invoke` or `make_context`. When both sides hold a mapping under the same key, the two mappings are merged recursively in the same way (existing entries win key by key). The merge happens while parsing the command that owns the option. As a result, a nested section such as `{"sub": {...}}` provides defaults for the subcommand `sub` through the usual default_map lookup by info name.
- Because the option is eager, it is processed before non-eager parameters, whatever order the decorators are written in, so later parameters see the merged defaults. Precedence for other parameters remains COMMANDLINE > ENVIRONMENT > DEFAULT_MAP > DEFAULT. `ctx.get_parameter_source(name)` reports `ParameterSource.DEFAULT_MAP` for values that came from the configuration file. The same precedence applies to the config path itself: a path given on the command line is used instead of one from the option's envvar.
- Missing files: if the path came from the command line or an environment variable and the file does not exist, a `click.BadParameter` is raised with the message `File '<path>' does not exist.` (exit code 2 in standalone mode). If the path came from the option's `default` and the file does not exist, it is silently ignored: nothing is loaded and the command runs normally.
- Load errors: if the loader raises any exception, a `click.BadParameter` is raised with the message `Could not load configuration file '<path>': <exception message>`. If the loader returns something that is not a mapping (e.g. a JSON list), a `click.BadParameter` is raised with the message `Configuration file '<path>' must contain a mapping at the top level.`.
- Resilient parsing, as used by shell completion (e.g. `make_context(..., resilient_parsing=True)`): the file is still loaded and merged so completion can see the defaults, but every error above is swallowed (missing file, unknown extension, parse error, non-mapping). Parsing then continues without raising and `default_map` is left unchanged.
- `config_option` is exported from the top-level `click` package.

## Interface
```python
click.config_option(*param_decls: str, default: str | os.PathLike[str] | None = None, loader: Callable[[str], Mapping[str, Any]] | None = None, **kwargs: Any) -> Callable[[FC], FC]  (also importable as click.decorators.config_option)
```

## Examples
- @click.command()
@click.config_option()
@click.option('--name', default='world')
def cli(name):
    click.echo(name)
# config.json: {"name": "from-file"}
# `cli --config config.json` prints 'from-file'; `cli --config config.json --name x` prints 'x'
- @click.group()
@click.config_option(envvar='APP_CONFIG', default='~/.app.toml')
def cli(): ...
# [sub] table in the TOML file provides defaults for subcommand `sub`
- @click.config_option(loader=lambda p: configparser_to_dict(p))  # any extension

## Constraints
- Work in `/repo`. Add the feature to the existing source code; existing behaviour must not change.
- Do not edit or delete existing tests (you may add your own).
- The existing test suite can be run with `python -m pytest`.
