# Claude Token Autopilot

**Put your Claude Code on a context diet.** It finds where your tokens really go, trims them without changing how Claude behaves, proves the change worked, and rolls it back if it did not.

One Python file. No dependencies. Everything stays on your machine.

![Dashboard overview (synthetic demo data)](docs/img/dashboard-overview.jpg)

> The screenshots use synthetic data. Try it yourself in 10 seconds, without touching your own logs:
> ```sh
> python tokenpilot.py demo --open
> ```

## Why this exists

In a long Claude Code session, every turn re-reads the whole conversation. So what you pay for is roughly **context size x number of turns**. Caching makes each read cheap, but a 500-turn session that grows to 700k tokens still re-reads an enormous amount.

Most advice focuses on shorter answers or shorter prompts. Measured on real logs, the big levers are usually different:

- **Long sessions.** A few very long sessions can carry most of your cost. Starting fresh at the right moment is the biggest saving.
- **A heavy fixed start.** Skills, plugins, connectors and hooks load before you type anything, and are re-read every turn.
- **Cache busts.** Turns that rewrite a huge context instead of reading it from cache.

Claude Token Autopilot measures these on **your** history, so you fix what is actually expensive for you.

## What you get

| | |
|---|---|
| **Doctor** | Plain-language findings, ranked, each with evidence from your own logs. |
| **Startup anatomy** | What is inside the first ~100k tokens of every session: system prompt, tool list, skills, connector notes, hooks. |
| **Dashboard** | One local HTML file: cost split, context growth, plugin cost vs use, before/after results, autopilot log. |
| **Nudge** | A one-line note shown **to you** (never to Claude) when a session gets big. |
| **Experiments** | Every change is timestamped. Sessions before vs after are compared and labelled *better*, *no clear change* or *worse*. |
| **Autopilot** | Once a day it rescans, **rolls back anything that measures worse**, and tunes the nudge limit to your session sizes. |
| **Skill** | Optional Claude Code skill so Claude can run the report and write a handoff for you. |

![Findings, experiments and autopilot](docs/img/dashboard-results.jpg)

## Quick start

```sh
git clone https://github.com/Power555AA/claude-token-autopilot
cd claude-token-autopilot

python tokenpilot.py demo --open        # see it with fake data first
python tokenpilot.py doctor             # your own findings (read-only)
python tokenpilot.py dashboard --open   # your own dashboard (read-only)
```

Then, one step at a time (every command is a dry run until you add `--yes`):

```sh
python tokenpilot.py apply nudge --yes  # nudge when context gets big
python tokenpilot.py apply auto  --yes  # optional: daily auto-check and auto-rollback
python tokenpilot.py compare            # did it help?
python tokenpilot.py rollback nudge     # undo anything, any time
```

New here? Read the [complete guide](docs/GUIDE.md) and the [use cases](docs/USE_CASES.md).

## Safe by design

- **Claude's behaviour is untouched.** Nothing is added to Claude's context, prompts or answer style. The nudge is a user-facing message only.
- **Dry run first.** `apply`, `rollback` and `autopilot` change nothing without `--yes`.
- **Backed up and reversible.** Settings are copied to `~/.token-pilot/backups/` before any edit. Each change has a `rollback`.
- **Private.** It reads `~/.claude/projects/*/*.jsonl` and keeps only sizes, counts and timestamps. Message text is never stored or printed (there is a test for it).
- **Autopilot is conservative.** It applies only levers you list in `auto_apply` (default: just the nudge). It never turns off plugins by itself.
- **Hooks never break your session.** The hook swallows its own errors and prints nothing unless it has something to tell you.

## How it compares

| | [ccusage](https://github.com/ryoppippi/ccusage) | Claude Token Autopilot |
|---|---|---|
| Main job | Usage and cost reports by day, session and model | Explain *why* sessions cost what they do, and fix it |
| Startup anatomy | - | Yes |
| Applies reversible changes | - | Yes (nudge, skill parking, daily auto-check) |
| Verifies a change worked | - | Before/after comparison with verdicts |
| Runtime | Node | Python, standard library only |

They are complementary: use ccusage for reporting, this for diagnosing and trimming.

## Honest limits

- Costs are **relative weights** (input 1, cache read 0.1, cache write 1.25-2, output 5), not your bill or your plan's limit accounting.
- Before/after is **not a controlled experiment**. Your tasks change between sessions. Read "better" as a strong hint.
- Startup sizes are estimates (4 characters per token). A large part of the start is built in and cannot be trimmed.
- The numbers behind the tuned nudge limit are a simple heuristic, documented in the code.
- Subagent log files in subfolders are not scanned.
- It relies on the current Claude Code transcript format. Unknown fields are ignored, but a format change can break parsing. Please open an issue.
- Developed on Windows against real logs. CI passes the unit tests on Linux, macOS and Windows with Python 3.9, 3.11 and 3.13; the tests use synthetic logs, so please report anything that differs on your real setup.

## Contributing

Issues and pull requests welcome, especially: new findings for the doctor, support for other transcript layouts, and real-world before/after results. See [CONTRIBUTING.md](CONTRIBUTING.md).

```sh
python -m unittest discover -s tests
```

MIT licensed.
