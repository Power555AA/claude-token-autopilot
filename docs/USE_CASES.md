# Use cases

Each case: the symptom, what to run, what you will see, and what to expect. All commands are read-only unless they say `--yes`.

## 1. "My sessions feel expensive and I do not know why"

```sh
python tokenpilot.py doctor
python tokenpilot.py dashboard --open
```

You get ranked findings with numbers from your own logs: fixed start size, how much cost sits in your longest sessions, cache busts. Expect one or two clear culprits, not twenty tips.

## 2. Long agent sessions (hundreds of turns)

**Symptom:** one project session keeps going for days and grows past 400k tokens.
**Run:** `apply nudge --yes`, then use the handoff habit (guide, section 4).
**Expect:** the largest saving of any lever, because it attacks size x turns directly. The doctor prints a rough upper bound for your history. It is an upper bound, since a restart costs you some re-explaining.

## 3. "I installed too many plugins and connectors"

**Symptom:** every session starts around 100k tokens before you type.
**Run:** the dashboard's *What is in the first N tokens* and *Plugins* panels.
**Expect:** a breakdown of what you can influence (skill list, tool names, connector notes, hooks) and which plugins you never used. A large share of the start is built in and cannot be trimmed, so expect modest gains here, but they apply to every turn of every session.

## 4. "Prove that my change helped"

**Run:** apply one change at a time, work normally, then `compare` (or open the dashboard's *Experiments* panel).
**Expect:** a verdict per change after 3 sessions. Useful for teams or blog posts, with the caveat that it is not a controlled test.

## 5. "Set it and forget it"

**Run:** `apply auto --yes`.
**Expect:** once a day it rescans, rolls back anything that got worse, keeps the nudge limit matched to your sessions, and logs it. You only hear from it when it changes something.

## 6. "Why did usage jump on that one day?"

**Run:** open the dashboard and look at *How context grows* and the *Costliest sessions* table (turns, start, median, peak, cache busts).
**Expect:** the sessions responsible, and whether it was length, a cache bust, or a compaction (a sudden drop in the line).

## 7. "Is it safe to run on a work machine?"

- Reads only `~/.claude/projects/*/*.jsonl`; stores sizes, counts and timestamps; never message text.
- No network access, no dependencies, no telemetry.
- Edits only `~/.claude/settings.json` (a Stop hook) and, if you ask, skill folders you name. Backups first, rollback available.
- The code is one readable file. Please read it before running it.

## 8. "I want to try it without my data"

```sh
python tokenpilot.py demo --open
```

Builds a dashboard from synthetic sessions in a temp folder. Nothing of yours is read or written.

## 9. "I want Claude to run it for me"

```sh
python tokenpilot.py apply skill --yes
```

Then ask Claude: "show my token usage" or "write a handoff". The skill is read-only by default and never applies a change without your explicit yes.

## 10. "I maintain a Claude Code plugin or MCP server"

Use the startup panel to see what your plugin adds to every session start, and compare versions with the Experiments panel. Smaller descriptions and fewer always-loaded tools pay off for all your users.
