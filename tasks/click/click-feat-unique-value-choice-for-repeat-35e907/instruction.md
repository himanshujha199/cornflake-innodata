# Unique-value Choice for repeated options and variadic arguments

Some CLIs accept a choice option several times, e.g. `--format json --format csv`, or a variadic positional argument of choices. Giving the same choice twice is usually a mistake. Users want click to reject it, and want shell completion to stop suggesting choices that were already given. This adds a `unique` flag to `click.Choice` for that.

## Requirements
- `click.Choice` (also `click.types.Choice`) accepts a new keyword parameter `unique: bool = False` after `case_sensitive`, stored as the `unique` attribute. With the default `False`, behaviour is unchanged: duplicates are accepted and completion suggests every choice.
- When `unique=True` and the parameter takes several values (an option with `multiple=True`, or a parameter with `nargs=-1` or `nargs>1`), the converted values are checked for repeats after type conversion. Two values are the same if `Choice.normalize_choice` gives the same result for both, so `case_sensitive=False` and the context's `token_normalize_func` apply. For `multiple=True` together with `nargs>1`, the values from all groups are combined into one list before checking.
- A repeated choice raises `click.BadParameter` with the message `{normalized!r} was given more than once.`, where `normalized` is the normalized form of the repeated value (e.g. `'json' was given more than once.`). In standalone mode, the usual output is `Error: Invalid value for '--format': 'json' was given more than once.` with exit code 2. With `case_sensitive=False`, `--format json --format JSON` reports `'json'`.
- The duplicate check applies wherever the value came from: command line, environment variable (including space-separated envvar values for multiple options), `default_map`, or prompt.
- When the parameter takes only one value (`nargs=1` and not `multiple`), `unique=True` has no effect on validation or completion.
- Shell completion: for a `unique=True` Choice on a parameter that takes several values, the suggestions leave out every choice whose normalized form matches a value already parsed from earlier tokens (the partly parsed value in `ctx.params`). This works for repeated options (`--format json --format <TAB>`) and for variadic positional arguments (`cli json <TAB>`). Remaining choices keep their declared order. The duplicate check does not run while completion is parsing (resilient parsing), so completion never fails because of it.
- `Choice.to_info_dict()` includes the key `unique` (value `True`) alongside `choices` and `case_sensitive` when `unique=True`. When `unique` is `False`, the info dict is unchanged from before (no `unique` key), so existing documentation tooling output stays the same.

## Interface
```python
click.Choice(choices, case_sensitive=True, unique=False)  # also click.types.Choice; attribute `unique: bool`; to_info_dict() gains 'unique': True when unique is enabled
```

## Examples
- @click.option('--format', multiple=True, type=click.Choice(['json', 'csv'], unique=True))  -> `--format json --format json` fails with "Invalid value for '--format': 'json' was given more than once."
- Completion of `cli --format json --format ` with choices ['json', 'csv', 'xml'] and unique=True suggests ['csv', 'xml'].
- click.Choice(['a'], unique=True).to_info_dict() -> {'choices': ('a',), 'case_sensitive': True, 'unique': True, 'param_type': 'Choice', 'name': 'choice'}
- click.Choice(['a']).to_info_dict() -> {'choices': ('a',), 'case_sensitive': True, 'param_type': 'Choice', 'name': 'choice'}

## Constraints
- Work in `/repo`. Add the feature to the existing source code; existing behaviour must not change.
- Do not edit or delete existing tests (you may add your own).
- The existing test suite can be run with `python -m pytest`.
