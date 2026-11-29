---
name: token-pilot
description: Show or reduce Claude Code token usage. Use when asked about token cost, usage dashboard, long sessions, or a handoff to a fresh session.
---

# token-pilot

`tokenpilot.py` sits next to this file. It reads local Claude Code logs; it never stores or prints message text.

## Report (read-only, safe any time)

- `python tokenpilot.py doctor` - ranked findings in plain words.
- `python tokenpilot.py dashboard --open` - rebuild and open the dashboard.
- `python tokenpilot.py compare` - before/after result of changes already applied.
- `python tokenpilot.py demo --open` - dashboard with synthetic data, to show how it looks.

Summarise findings in the user's language. Quote the tool's numbers; do not invent any.

## Changes (only when the user says yes)

Every change is a dry run until `--yes`, is backed up, and can be undone with `rollback`.

- `apply nudge --yes` - Stop hook that shows the USER one line when context is large. Adds nothing to Claude's context.
- `apply auto --yes` - once a day: rescan, roll back any change that measures worse, tune the nudge limit.
- `apply diet --only <skill-folder> --yes` - park unused user-level skill folders. Plugins are turned off by the user in the Claude app.
- `rollback <nudge|diet|skill|auto>` - undo.
- `autopilot` - dry run. `autopilot --yes` acts, only on levers in `auto_apply`.

Never run `apply`, `rollback` or `autopilot` with `--yes` unless the user asked for that exact thing in this conversation.

## Handoff (when asked, or after the nudge)

Write `HANDOFF.md` in the project root: goal, decisions, files changed, done, next, commands to run. Under 60 lines, facts only. Then tell the user to start a new session and say "read HANDOFF.md". Do not delete the old session.
