# Complete guide

From zero to a working, self-checking setup in about 15 minutes. Every step is optional and reversible.

## 1. The idea in one minute

- Claude re-reads the whole conversation (the **context**) on every turn.
- Caching makes that cheap per token, but cost still grows with **context size x number of turns**.
- Two things inflate it: a heavy **fixed start** (skills, plugins, connectors, hooks load before you type) and very **long sessions**.
- So the main fixes are: lighten the start, and start fresh before a session gets huge.

## 2. Install

You need Python 3.9 or newer. There is nothing to install.

```sh
git clone https://github.com/Power555AA/claude-token-autopilot
cd claude-token-autopilot
python tokenpilot.py demo --open    # no data of yours is read
```

## 3. Day 0: measure (read-only)

```sh
python tokenpilot.py doctor
python tokenpilot.py dashboard --open
```

Reading the dashboard, top to bottom:

| Panel | What it tells you | What to look for |
|---|---|---|
| KPI row | Cache hit rate, average context per turn, fixed-start share, cache-bust waste | Hit rate above ~90% is healthy. A fixed-start share above ~20% means the start is worth trimming. |
| Where the cost goes | Split of relative cost: cache read, cache write, fresh input, output | Cache read is normally the biggest. If output is under ~15%, forcing short answers will not help. |
| What is in the first N tokens | Estimated parts of the session start | Blue bars are things you can influence. Grey is fixed by Claude Code. |
| How context grows | Context size per turn for your costliest sessions | Steep lines crossing the nudge limit are your best candidates. A sudden drop is a compaction. |
| What to do | Ranked findings with evidence | Start at the top. |
| Experiments | Before/after for each change you applied | See section 6. |
| Autopilot | Status and the last actions | Empty until you enable it. |
| Plugins | Skill-list size per plugin vs how often you used it | "Never used" plugins are candidates to turn off. |

## 4. Day 0: the biggest lever, long sessions

```sh
python tokenpilot.py apply nudge          # dry run: shows exactly what will be edited
python tokenpilot.py apply nudge --yes
```

This adds one `Stop` hook to `~/.claude/settings.json` (a backup is saved first). When your context passes the limit (default 300k tokens) you see one line, for example:

> token-pilot: context is ~340k tokens and is re-read every turn. Time to wrap up: type /handoff, then open a new session and say 'continue'.

Claude does not see this message and nothing is added to its context. It repeats only after another +100k tokens.

**When you see it**, ask Claude for a handoff, then start a new session:

1. "Write HANDOFF.md: goal, decisions, files changed, what is done, what is next, commands to run. Under 60 lines."
2. Open a new session in the same folder and say "Read HANDOFF.md and continue."

With the optional skill installed (`python tokenpilot.py apply skill --yes`), you can just say "handoff".

## 5. Day 1-3: lighten the start

The doctor shows how much of your start is controllable. Typical places:

- **Plugins and connectors you do not use.** Turn them off in the Claude app. The dashboard's plugin table shows which ones add the most and which you never called.
- **User-level skills you do not use.** Park them safely: `python tokenpilot.py apply diet --only name1,name2 --yes`. They move to `~/.token-pilot/parked-skills/` and `rollback diet` brings them back.
- **Cache busts.** Avoid adding or removing plugins and connectors mid-session, and start fresh after long breaks (an idle cache expires).

## 6. Did it work? Reading verdicts

```sh
python tokenpilot.py compare
```

Each applied change is stored with a timestamp. Sessions that started before are compared with sessions that started after, on one metric:

| Change | Metric | Better means |
|---|---|---|
| `nudge` | cost per turn | lower |
| `diet` | tokens at session start | lower |

| Verdict | Meaning | What to do |
|---|---|---|
| collecting data | Fewer than 3 sessions since the change | Keep working normally. |
| better | At least 5% improvement | Keep it. |
| no clear change | Within +-5% | Not harmful, but not proven. Keep it if it costs you nothing. |
| worse | At least 5% worse | Roll it back (autopilot does this for you if enabled). |

This is a before/after comparison, not a controlled test. Your work changes between sessions, so give it several sessions and treat the verdict as evidence, not proof.

## 7. Auto mode (set and forget)

```sh
python tokenpilot.py autopilot            # dry run: shows what it would do
python tokenpilot.py apply auto --yes     # runs once a day from the Stop hook
```

Once a day, quietly, it:

1. rescans your logs and rebuilds the dashboard,
2. **rolls back any change whose verdict is "worse"**,
3. installs the nudge if it is missing (only levers in `auto_apply`),
4. tunes the nudge limit to about 200k above your usual session start (kept between 150k and 400k),
5. writes what it did to `~/.token-pilot/autopilot.log` and tells you in one line if it changed anything.

It never turns off plugins, never edits anything except the levers above, and `rollback auto` switches it off.

Prefer a scheduler over the hook? Run `python tokenpilot.py autopilot --yes` daily from cron, launchd or Windows Task Scheduler.

## 8. Configuration

`~/.token-pilot/config.json` (all keys optional):

| Key | Default | Meaning |
|---|---|---|
| `nudge_tokens` | 300000 | Context size that triggers the nudge. |
| `auto_apply` | `["nudge"]` | Levers autopilot may apply by itself. |
| `auto_tune` | `true` | Let autopilot adjust `nudge_tokens`. Set `false` to pin your own value. |
| `auto_daily` | `false` | Set by `apply auto`. |
| `min_sessions_after` | 3 | Sessions needed before a verdict. |
| `change_threshold` | 0.05 | Size of change that counts as better or worse. |

Environment overrides for testing: `TOKENPILOT_HOME`, `TOKENPILOT_PROJECTS`, `TOKENPILOT_SETTINGS`, `TOKENPILOT_SKILLS`.

## 9. Troubleshooting

- **"no sessions found"**: transcripts live in `~/.claude/projects/<project>/*.jsonl`. Set `TOKENPILOT_PROJECTS` if yours are elsewhere.
- **The nudge never appears**: check `~/.claude/settings.json` has a `Stop` hook containing `tokenpilot.py nudge`, and that `python` in that command is on your PATH.
- **Numbers look odd**: costs are relative weights and token sizes are estimates. See "Honest limits" in the README.
- **A change made things worse**: `python tokenpilot.py rollback <lever>`.

## 10. Uninstall

```sh
python tokenpilot.py rollback auto
python tokenpilot.py rollback nudge
python tokenpilot.py rollback diet
python tokenpilot.py rollback skill
```

Then delete `~/.token-pilot/`. Your Claude Code files are back exactly as before (backups are in `~/.token-pilot/backups/` until you delete them).
