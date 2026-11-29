"""Synthetic Claude Code transcripts for `tokenpilot.py demo`.

Everything here is made up: no real project, text or usage. The shapes are
realistic (cache reads dominate, long sessions grow to hundreds of thousands
of tokens, occasional compaction and cache busts) so the dashboard has
something honest-looking to show. The dashboard labels it as demo data.
"""
import datetime as dt
import json
import os
import random

PROJECTS = ["demo-webapp", "demo-research-notes", "demo-data-pipeline", "demo-mobile-app"]
PLUGINS = {"acme-docs": 24, "demo-web": 18, "legacy-tools": 38, "notes-kit": 9}  # skill lines each
USED = {"acme-docs": 0.35, "demo-web": 0.2}  # chance a session calls a skill from that plugin


def iso(t):
    return dt.datetime.fromtimestamp(t, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def attach(t, **a):
    return {"type": "attachment", "timestamp": iso(t), "attachment": a}


def startup_lines(t0, rng, shrink):
    skills = []
    for plug, n in PLUGINS.items():
        keep = n - (6 if (shrink and plug == "legacy-tools") else 0)
        skills += [f"- {plug}:skill-{i}: {'Use when working on demo tasks. ' * 3}" for i in range(keep)]
    return [
        attach(t0, type="skill_listing", content="\n".join(skills), skillCount=len(skills), isInitial=True),
        attach(t0 + 1, type="deferred_tools_delta", addedLines=["mcp__demo__tool_%d" % i for i in range(420)]),
        attach(t0 + 1, type="mcp_instructions_delta", addedBlocks=["x" * 15000]),
        attach(t0 + 1, type="agent_listing_delta", isInitial=True, addedLines=["agent line " * 8] * 40),
        attach(t0 + 2, type="prompt_snapshot", systemPrompt=["s" * 30000]),
        attach(t0 + 3, type="hook_success", hookEvent="SessionStart", hookName="SessionStart:startup",
               command="node demo-session-start.mjs", content="h" * 14000, stdout="h" * 14000),
    ]


def turn(rid, t, ctx, prev, bust, rng, tools):
    write = ctx if bust else max(0, ctx - prev)
    read = 0 if bust else prev
    content = [{"type": "text", "text": "."}] + tools
    return {"type": "assistant", "requestId": rid, "timestamp": iso(t), "isSidechain": False,
            "message": {"content": content, "usage": {
                "input_tokens": 2, "cache_creation_input_tokens": write, "cache_read_input_tokens": read,
                "output_tokens": rng.randint(150, 900),
                "cache_creation": {"ephemeral_1h_input_tokens": write, "ephemeral_5m_input_tokens": 0}}}}


def generate(projects_dir, state_dir, seed=7):
    rng = random.Random(seed)
    base = dt.datetime(2026, 9, 1, 9, 0, tzinfo=dt.timezone.utc).timestamp()
    n_sessions, diet_at, nudge_at = 26, 7, 14
    ledger, t_diet, t_nudge = [], None, None
    for i in range(n_sessions):
        t0 = base + i * 3 * 86400 + rng.randint(0, 6 * 3600)
        if i == diet_at:
            t_diet = t0 - 60
        if i == nudge_at:
            t_nudge = t0 - 60
        after_nudge = i >= nudge_at
        shrink = i >= diet_at
        first = int(rng.gauss(97000, 4000)) - (2500 if shrink else 0)
        long_run = rng.random() < 0.55
        if after_nudge:
            limit = rng.randint(230000, 330000)  # the user obeyed the nudge and restarted
            n_turns = rng.randint(60, 190) if long_run else rng.randint(15, 70)
        else:
            limit = 10 ** 9
            n_turns = rng.randint(220, 540) if long_run else rng.randint(15, 80)
        proj = PROJECTS[i % len(PROJECTS)]
        rows = startup_lines(t0, rng, shrink)
        ctx, prev, t = first, 0, t0 + 10
        plug_used = [p for p, pr in USED.items() if rng.random() < pr]
        for k in range(n_turns):
            t += rng.randint(8, 140)
            if k and k % 190 == 0 and not after_nudge and ctx > 500000 and rng.random() < 0.5:
                ctx, bust = first + 60000, True  # /compact
            else:
                ctx = ctx + (rng.randint(800, 2600) if k else 0)
                bust = k > 20 and rng.random() < 0.012
            tools = []
            if k == 3 and plug_used:
                tools = [{"type": "tool_use", "id": f"t{i}", "name": "Skill", "input": {"skill": f"{plug_used[0]}:skill-1"}}]
            rows.append(turn(f"r{i}-{k}", t, ctx, prev, bust, rng, tools))
            prev = ctx
            if ctx >= limit:
                break
        d = os.path.join(projects_dir, proj)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, f"demo{i:04d}.jsonl"), "w", encoding="utf8") as f:
            for r in rows:
                f.write(json.dumps(r) + "\n")
    os.makedirs(state_dir, exist_ok=True)
    ledger = [
        {"lever": "diet", "applied_at": t_diet, "status": "active", "details": {"moved": ["old-unused-skill"]}},
        {"lever": "nudge", "applied_at": t_nudge, "status": "active", "details": {}},
        {"lever": "auto", "applied_at": t_nudge + 60, "status": "active", "details": {}},
    ]
    json.dump(ledger, open(os.path.join(state_dir, "levers.json"), "w"))
    json.dump({"auto_daily": True}, open(os.path.join(state_dir, "config.json"), "w"))
    end = base + n_sessions * 3 * 86400
    stamp = lambda t: dt.datetime.fromtimestamp(t).strftime("%Y-%m-%dT%H:%M")
    log = [f"{stamp(t_nudge + 3600)} ACT installed nudge",
           f"{stamp(end - 6 * 86400)} ACT tuned nudge limit 400k -> 300k (your sessions start at ~95k)",
           f"{stamp(end - 3 * 86400)} ACT checked - nothing to do",
           f"{stamp(end - 86400)} ACT checked - nothing to do"]
    open(os.path.join(state_dir, "autopilot.log"), "w", encoding="utf8").write("\n".join(log) + "\n")
