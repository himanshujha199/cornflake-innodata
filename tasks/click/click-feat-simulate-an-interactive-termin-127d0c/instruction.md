# Simulate an interactive terminal in CliRunner (tty option)

Code paths that only run when output goes to a terminal can't be tested with CliRunner today. This covers progress bar rendering, click.clear(), click.pause() and pager selection. CliRunner's isolated streams never report isatty(), so those code paths are always skipped. Users want an opt-in way to make the isolated streams look like a terminal, so the TTY code paths actually run and their output lands in result.output. The pager must not spawn a real subprocess in tests, and calls that would touch the real terminal (raw mode) must stay away from it.

## Requirements
- CliRunner accepts a new keyword argument `tty: bool = False`, stored as the attribute `runner.tty`. CliRunner.invoke accepts a new keyword argument `tty: bool | None = None`. When it is None the runner's value is used, otherwise the invoke value overrides the runner's (both True over False and False over True). CliRunner.isolation also accepts `tty: bool | None = None` with the same resolution.
- With tty enabled, sys.stdin, sys.stdout and sys.stderr inside the isolation all return True from isatty(). With tty disabled (the default), all three return False, exactly as before.
- With tty enabled, click.progressbar writing to the default stdout renders the terminal form of the bar into result.output. Each rendered line is prefixed with click._termui_impl.BEFORE_BAR, and click._termui_impl.AFTER_BAR is written when the bar finishes, so the output ends with AFTER_BAR. With invoke(color=True) the escape codes are kept. Without tty, a progress bar still only prints its label once followed by a newline, e.g. output 'L\n' for label 'L'.
- With tty enabled, a progress bar created with width=0 (autowidth) uses the runner's forced terminal width of 80 columns instead of querying the real terminal. Environment variables such as COLUMNS are ignored for this. Example: label 'L', show_percent=False, show_eta=False and the default bar_template give a 5-character frame, so the final rendered line is 'L  [' + '#'*75 + ']'.
- With tty enabled, click.clear() writes '\x1b[2J\x1b[1;1H' to stdout. Colour stripping is still controlled by invoke's `color` argument, not by tty. With color=True the output is exactly that sequence. With the default color=False the sequence is stripped and the output is empty. Without tty, click.clear() writes nothing.
- With tty enabled, click.pause() prints its info message (default 'Press any key to continue...') without a newline. It then consumes exactly one character from the runner's input, without echoing it, through the runner's patched getchar, and then prints a newline. Example: with input 'ab', pause() followed by echoing repr(sys.stdin.read()) gives 'Press any key to continue...\n\'b\'\n'. A custom info such as 'Go' gives 'Go\n'. Without tty, pause() does nothing and consumes no input.
- With tty enabled, the pager (click.echo_via_pager / click.get_pager_file) never spawns a subprocess, even if PAGER is set. It falls back to the null pager writing to captured stdout, e.g. echo_via_pager('hello') gives output 'hello\n'. ANSI stripping in the pager follows invoke's `color` argument when no explicit pager color is given. With color=False, styled text is written unstyled. With color=True, the styles are preserved.
- With tty enabled, click.termui.raw_terminal() is a context manager that yields -1 and does not touch the real terminal.
- All patches are applied only for the duration of the isolation and are restored afterwards. The default tty=False keeps the previous behaviour exactly.

## Interface
```python
click.testing.CliRunner(charset: str = 'utf-8', env=None, echo_stdin: bool = False, catch_exceptions: bool = True, capture: CaptureMode = 'sys', tty: bool = False)
```
```python
click.testing.CliRunner.invoke(cli, args=None, input=None, env=None, catch_exceptions=None, color: bool = False, tty: bool | None = None, **extra) -> Result
```
```python
click.testing.CliRunner.isolation(input=None, env=None, color: bool = False, tty: bool | None = None)
```

## Examples
- runner = CliRunner(tty=True); runner.invoke(cli, color=True)  # click.clear() -> output '\x1b[2J\x1b[1;1H'
- CliRunner().invoke(cli, tty=True)  # sys.stdout.isatty() is True inside cli
- CliRunner(tty=True).invoke(cli, tty=False)  # behaves like today
- CliRunner(tty=True).invoke(pause_cli, input='ab')  # 'Press any key to continue...\n' and 'b' left on stdin

## Constraints
- Work in `/repo`. Add the feature to the existing source code; existing behaviour must not change.
- Do not edit or delete existing tests (you may add your own).
- The existing test suite can be run with `python -m pytest`.
