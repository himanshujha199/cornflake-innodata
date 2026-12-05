# Strict default_map validation

Many applications load a configuration file into `Context.default_map` to supply defaults for options and arguments. Right now any key that doesn't match a parameter is silently ignored. So a typo like `prot` instead of `port`, or a misspelled subcommand section, goes unnoticed and the user's setting is never applied. I'd like an opt-in strict mode that reports unknown keys in the default map as a usage error and suggests the closest valid key. It must not force lazily loaded groups to import every subcommand.

## Requirements
- `click.Context` accepts a new keyword argument `strict_default_map`. If it is not given (or is `None`), the context inherits the value from its parent context, or uses `False` if there is no parent. The resolved value is stored as a boolean in the `Context.strict_default_map` attribute. It can also be set through `context_settings={'strict_default_map': True}`, or passed as an extra keyword to `main()` / `CliRunner.invoke()`, like other context settings. Strict mode is off by default. When it is off, unknown keys are silently ignored exactly as before.
- In strict mode, a context's `default_map` is checked after that context's parameters have been parsed and processed. Each key must be either the name of one of the command's parameters or, for a `Group` (including `CommandCollection`), the name of a subcommand as returned by `list_commands(ctx)`. Any other key raises `click.UsageError`, which exits with code 2 in standalone mode.
- The unknown-key error message has the form `Unknown key 'prot' in default map for 'cli serve'. Did you mean 'port'?`. The key is shown with `repr`. The command is the context's `command_path`, also shown with `repr`. The suggestion sentence names only the single closest valid key (a parameter name or, for groups, a subcommand name), chosen by close string matching. If no valid key is close enough, the message ends after the first sentence, for example `Unknown key 'zzzzzz' in default map for 'cli'.`.
- Subcommand sections are validated lazily. When a group's map is checked, only subcommand names are consulted (through `list_commands`); no commands are loaded with `get_command`. A subcommand's nested map is validated only when that subcommand is actually invoked, as part of parsing its own context. Unknown keys inside the section of a subcommand that is not invoked are therefore not reported.
- When a subcommand is invoked and the group's default map has an entry for it whose value is not a mapping (and is not the internal UNSET sentinel), a `click.UsageError` is raised with the message `Value for subcommand 'serve' in default map for 'cli' must be a mapping.`. The first name is the subcommand name and the second is the group's `command_path`. A non-mapping value for a subcommand that is not invoked is not reported.
- The strict check ignores default map entries whose value is the internal `UNSET` sentinel (`click._utils.UNSET`), whatever their key.
- The strict check is skipped when the context uses resilient parsing, and when the context has no default map (`None`). The help option is eager and exits during parameter processing, so `--help` still works (exit code 0) even when the default map contains unknown keys.
- Valid keys keep working normally in strict mode. Parameter values from the default map are applied as usual, and nested subcommand maps are passed to the subcommand's context as usual.

## Interface
```python
click.Context(command, parent=None, ..., show_default=None, strict_default_map: bool | None = None)  # None inherits from parent, else False; stored as Context.strict_default_map (bool)
```
```python
click.Command(..., context_settings={'strict_default_map': True})
```

## Examples
- @click.command(context_settings={'strict_default_map': True})
@click.option('--port', default=80)
def cli(port): ...
# CliRunner().invoke(cli, [], default_map={'prot': 8080}) -> exit 2, output contains
# "Error: Unknown key 'prot' in default map for 'cli'. Did you mean 'port'?"
- # group 'cli' with subcommand 'serve', default_map={'serve': {'prot': 1}} and 'cli serve' invoked ->
# "Unknown key 'prot' in default map for 'cli serve'. Did you mean 'port'?"
- # default_map={'serve': 5}, 'cli serve' invoked ->
# "Value for subcommand 'serve' in default map for 'cli' must be a mapping."

## Constraints
- Work in `/repo`. Add the feature to the existing source code; existing behaviour must not change.
- Do not edit or delete existing tests (you may add your own).
- The existing test suite can be run with `python -m pytest`.
