# Declarative conflicts_with / requires between options

CLI authors keep writing parameter callbacks just to reject combinations like `--json` together with `--table`, or `--password` without `--user`. Those callbacks are repetitive and easy to get wrong. For example, they often fire on default values, or they run before a later option has been processed. I want to declare these relationships directly on the option. Click would then enforce them once all parameters are processed, show them in the help text, and leave defaults and completion alone.

## Requirements
- `click.Option` accepts two new keyword arguments, `conflicts_with` and `requires`. Each is a sequence of parameter names (the storage name, e.g. `"table"`, not the flag `"--table"`) and defaults to an empty sequence. They are stored on the option as tuples in the attributes `conflicts_with` and `requires` (default `()`). A single string is treated as one name.
- Only explicit values count. A parameter is explicitly set when its value source (`ctx.get_parameter_source(name)`) is COMMANDLINE, ENVIRONMENT or PROMPT, i.e. strictly less than `ParameterSource.DEFAULT_MAP`. Values from the parameter's default or from `default_map` are never explicit.
- The checks run after all of the command's parameters have been processed (including eager parameters and prompts). They only apply to an option that is itself explicitly set. Options whose value came from a default or `default_map` trigger neither rule.
- Conflicts: if an explicitly set option lists a name in `conflicts_with` and that parameter is also explicitly set, a `click.UsageError` is raised with the message `Option {hint} cannot be used with {other_hint}.`. Both hints come from each parameter's `get_error_hint(ctx)`. For example: `Option '--json' cannot be used with '--table'.` If the option has `show_envvar=True` and an `envvar`, the hint includes it, e.g. `Option '--json' (env var: 'JSON') cannot be used with '--table'.`
- Requires: if an explicitly set option lists a name in `requires` and that parameter is not explicitly set (missing, or sourced from its default or `default_map`), a `click.UsageError` is raised with the message `Option {hint} requires {other_hint}.`, e.g. `Option '--password' requires '--user'.`. A required parameter given through an environment variable satisfies `requires`.
- In standalone mode these errors behave like any usage error: exit code 2, with the message printed. With `standalone_mode=False` the `UsageError` propagates.
- When resilient parsing is enabled (e.g. `make_context(..., resilient_parsing=True)`, as used by shell completion), the conflict and requires checks are skipped entirely.
- If any name in `conflicts_with` or `requires` does not match the name of a parameter of the command, `Command.get_params(ctx)` raises `ValueError`. This validation runs as part of the `__debug__` checks that `get_params` already performs.
- Help output: an option with `conflicts_with` adds `conflicts with X` to its bracketed help extras, and an option with `requires` adds `requires Y`. X and Y list the referenced parameters, joined with `, `. Each one is shown as the first declared option string of the referenced option (e.g. `--table`), or the metavar for an argument. These items come after the existing items (env var, default, range, required) and use the same `; ` separator. Examples: `[conflicts with --table]`, `[conflicts with --table, --csv]`, `[requires --user]`, `[default: p; requires --user]`, `[required; conflicts with --table]`.
- `Option.get_help_extra(ctx)` returns these as the keys `conflicts_with` and `requires`, each a tuple of the display strings described above. The keys are only present when the corresponding list is non-empty.

## Interface
```python
click.Option(param_decls=None, ..., *, conflicts_with: collections.abc.Sequence[str] = (), requires: collections.abc.Sequence[str] = (), **attrs)
```
```python
click.Option.conflicts_with: tuple[str, ...]
```
```python
click.Option.requires: tuple[str, ...]
```
```python
click.types.OptionHelpExtra gains optional keys 'conflicts_with: tuple[str, ...]' and 'requires: tuple[str, ...]'
```

## Examples
- @click.command()
@click.option('--json', is_flag=True, conflicts_with=['table'])
@click.option('--table', is_flag=True)
def cli(json, table): ...
# cli --json --table  -> exit 2, "Error: Option '--json' cannot be used with '--table'."
- @click.command()
@click.option('--password', requires=['user'])
@click.option('--user')
def cli(password, user): ...
# cli --password x  -> exit 2, "Error: Option '--password' requires '--user'."
# cli --password x --user bob  -> ok
- # help: '--json  Output JSON.  [conflicts with --table]'

## Constraints
- Work in `/repo`. Add the feature to the existing source code; existing behaviour must not change.
- Do not edit or delete existing tests (you may add your own).
- The existing test suite can be run with `python -m pytest`.
