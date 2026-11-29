# Contributing

Thanks for helping. The project is deliberately small: one Python file, standard library only.

## Ground rules

1. **No dependencies.** Standard library only.
2. **Never store or print message text.** Only sizes, counts and timestamps. Add a test if you touch parsing.
3. **Changes to a user's files must be opt-in, dry-run by default, backed up and reversible.** Every new lever needs `apply`, `rollback` and a test that proves the file returns to its original state.
4. **Do not add anything to Claude's context.** Hooks must print nothing, or a `systemMessage` for the user only.
5. **Be honest in the UI.** Estimates are labelled as estimates.

## Dev loop

```sh
python -m unittest discover -s tests
python tokenpilot.py demo --open     # synthetic data
```

Tests use temporary folders via the `TOKENPILOT_*` environment variables; they never touch your real `~/.claude`.

## Good first contributions

- A new doctor finding (add it to `doctor()` with evidence and a test).
- Transcript layouts we do not parse yet (open an issue with a **redacted** sample: sizes and field names only).
- Real before/after results from your own use, in an issue, with how many sessions each side had.

## Reporting a bug

Include your OS, Python version, the command, and the error. Please do not paste transcript contents.
