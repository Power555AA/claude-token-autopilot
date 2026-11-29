#!/usr/bin/env python3
"""tokenpilot - see where your Claude Code tokens go, and trim them safely.

Everything is local and read-only except `apply`/`rollback`, which edit only
what they say they edit, back it up first, and log it. Message text is never
stored or printed: only sizes, counts and timestamps leave the transcripts.

Commands: scan | doctor | dashboard | apply | rollback | compare | autopilot | nudge
"""
import argparse, collections, contextlib, datetime as dt, glob, io, json, os, re, shutil, statistics, sys, tempfile, webbrowser

HOME = os.path.expanduser("~")
HERE = os.path.dirname(os.path.abspath(__file__))


def P(name, default):
    return os.environ.get(name) or default


PROJECTS = P("TOKENPILOT_PROJECTS", os.path.join(HOME, ".claude", "projects"))
SETTINGS = P("TOKENPILOT_SETTINGS", os.path.join(HOME, ".claude", "settings.json"))
USER_SKILLS = P("TOKENPILOT_SKILLS", os.path.join(HOME, ".claude", "skills"))
STATE = P("TOKENPILOT_HOME", os.path.join(HOME, ".token-pilot"))

# Relative price weights (fresh input = 1). Assumed, not your bill.
W_IN, W_W1H, W_W5M, W_READ, W_OUT = 1.0, 2.0, 1.25, 0.1, 5.0
CHARS_PER_TOKEN = 4.0
DEFAULT_CFG = {
    "nudge_tokens": 300000,      # warn (to you, not to Claude) above this context size
    "auto_apply": ["nudge"],     # levers autopilot may apply on its own
    "min_sessions_after": 3,     # sessions needed before a verdict is given
    "change_threshold": 0.05,    # +-5% = "no clear change"
    "min_turns": 5,              # ignore tiny sessions in comparisons
    "auto_daily": False,         # `apply auto` turns this on: check once a day from the hook
    "auto_tune": True,           # autopilot may adjust nudge_tokens to your own session sizes
}
METRIC = {"nudge": "cost_per_turn", "diet": "first_ctx"}


# ---------------------------------------------------------------- helpers
def ensure_state():
    os.makedirs(STATE, exist_ok=True)


def jload(path, default):
    try:
        with open(path, encoding="utf8") as f:
            return json.load(f)
    except Exception:
        return default


def jsave(path, obj):
    ensure_state() if path.startswith(STATE) else None
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf8") as f:
        json.dump(obj, f, indent=2, ensure_ascii=False)
    os.replace(tmp, path)


def cfg():
    c = dict(DEFAULT_CFG)
    c.update(jload(os.path.join(STATE, "config.json"), {}))
    return c


def epoch(s):
    try:
        return dt.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except Exception:
        return None


def clen(x):
    if isinstance(x, str):
        return len(x)
    return len(json.dumps(x, ensure_ascii=False)) if x is not None else 0


SKILL_LINE = re.compile(r"^\s*-\s+([A-Za-z0-9_.\-]+(?::[A-Za-z0-9_.\-]+)?)")
CMD_NAME = re.compile(r"<command-name>/?([^<\s]+)</command-name>")


# ------------------------------------------------------------------- scan
def scan_file(path):
    turns, order = {}, []
    tools, plugins = collections.Counter(), collections.Counter()
    startup = {}
    skill_chars, hook_chars = collections.Counter(), collections.Counter()
    t_first = t_last = None
    fh = open(path, encoding="utf8", errors="replace")
    for line in fh:
        try:
            o = json.loads(line)
        except Exception:
            continue
        ts = epoch(o.get("timestamp") or "")
        if ts:
            t_first = ts if t_first is None else min(t_first, ts)
            t_last = ts if t_last is None else max(t_last, ts)
        t = o.get("type")
        m = o.get("message") or {}
        if t == "assistant":
            u, rid = m.get("usage"), o.get("requestId") or o.get("uuid")
            if u and rid:
                if rid not in turns:
                    order.append(rid)
                old = turns.get(rid)
                if not old or u.get("output_tokens", 0) >= old[0].get("output_tokens", 0):
                    turns[rid] = (u, bool(o.get("isSidechain")))
            for b in m.get("content") or []:
                if isinstance(b, dict) and b.get("type") == "tool_use":
                    name = b.get("name", "?")
                    tools[name] += 1
                    if name == "Skill":
                        sk = str((b.get("input") or {}).get("skill", ""))
                        if ":" in sk:
                            plugins[sk.split(":")[0]] += 1
                    elif name.startswith("mcp__plugin_"):
                        plugins[name[len("mcp__plugin_"):].split("_")[0]] += 1
        elif t == "user":
            c = m.get("content")
            txt = c if isinstance(c, str) else " ".join(
                b.get("text", "") for b in (c or []) if isinstance(b, dict) and b.get("type") == "text")
            for cm in CMD_NAME.findall(txt[:3000]):
                if ":" in cm:
                    plugins[cm.split(":")[0]] += 1
        elif t == "attachment":
            a = o.get("attachment") or {}
            k = a.get("type")
            if k == "skill_listing" and "skills" not in startup:
                content = a.get("content") or ""
                startup["skills"] = len(content)
                startup["skill_count"] = a.get("skillCount")
                for ln in content.splitlines():
                    mm = SKILL_LINE.match(ln)
                    if mm:
                        nm = mm.group(1)
                        skill_chars[nm.split(":")[0] if ":" in nm else "(standalone)"] += len(ln) + 1
            elif k == "deferred_tools_delta" and "tool_names" not in startup:
                startup["tool_names"] = sum(len(str(x)) + 1 for x in a.get("addedLines") or [])
            elif k == "mcp_instructions_delta" and "mcp_instr" not in startup:
                startup["mcp_instr"] = sum(len(str(x)) for x in a.get("addedBlocks") or [])
            elif k == "agent_listing_delta" and "agents" not in startup:
                startup["agents"] = sum(len(str(x)) for x in a.get("addedLines") or [])
            elif k == "prompt_snapshot" and "system_prompt" not in startup:
                startup["system_prompt"] = clen(a.get("systemPrompt"))
            elif k in ("hook_success", "hook_additional_context") and a.get("hookEvent") == "SessionStart":
                if ts and t_first and ts - t_first < 180:
                    if k == "hook_success":
                        n = len(a.get("content") or "")
                        cmd = [x.strip('"') for x in str(a.get("command", "")).split() if "/" in x or "\\" in x or "." in x]
                        label = a.get("hookName", "hook") + (" " + os.path.basename(cmd[-1].replace("\\", "/")) if cmd else "")
                    else:
                        n = clen(a.get("content"))
                        label = "SessionStart additionalContext"
                    if n > 5:
                        hook_chars[label[:60]] += n
    rows = []
    for rid in order:
        u, side = turns[rid]
        cc = u.get("cache_creation") or {}
        w1, w5 = cc.get("ephemeral_1h_input_tokens"), cc.get("ephemeral_5m_input_tokens")
        wt = u.get("cache_creation_input_tokens", 0)
        if w1 is None and w5 is None:
            w1, w5 = wt, 0
        rows.append(dict(inp=u.get("input_tokens", 0), w1=w1 or 0, w5=w5 or 0, wr=wt,
                         rd=u.get("cache_read_input_tokens", 0), out=u.get("output_tokens", 0), side=side))
    fh.close()
    if not rows:
        return None
    main = [r for r in rows if not r["side"]] or rows
    ctx = [r["inp"] + r["wr"] + r["rd"] for r in main]
    cost = sum(r["inp"] * W_IN + r["w1"] * W_W1H + r["w5"] * W_W5M + r["rd"] * W_READ + r["out"] * W_OUT for r in rows)
    busts, waste, prev = 0, 0.0, 0
    for r, c in zip(main, ctx):
        if prev >= 20000 and r["wr"] > 0.5 * prev:
            busts += 1
            waste += r["wr"] * (W_W1H - W_READ)
        prev = c
    first = ctx[0]
    save = {}
    for thr in (200000, 300000, 400000):
        above = [c for c in ctx if c > thr]
        save[str(thr)] = max(0.0, sum(c - (first + 40000) for c in above) * W_READ)
    step = max(1, len(ctx) // 48)
    return dict(
        id=os.path.basename(path)[:8], project=os.path.basename(os.path.dirname(path)),
        start=t_first, end=t_last, turns=len(rows), main_turns=len(main),
        first_ctx=first, median_ctx=int(statistics.median(ctx)), peak_ctx=max(ctx),
        inp=sum(r["inp"] for r in rows), write=sum(r["wr"] for r in rows),
        read=sum(r["rd"] for r in rows), out=sum(r["out"] for r in rows),
        cost=cost, cost_per_turn=cost / len(rows), busts=busts, bust_waste=waste, save_units=save,
        curve=[round(c / 1000, 1) for c in ctx[::step]], curve_step=step,
        tools=dict(tools.most_common(25)), plugins=dict(plugins),
        startup=startup, skill_chars=dict(skill_chars), hook_chars=dict(hook_chars),
    )


def scan():
    ensure_state()
    out = []
    for f in sorted(glob.glob(os.path.join(PROJECTS, "*", "*.jsonl"))):
        try:
            s = scan_file(f)
        except Exception as e:  # one bad file must not stop the scan
            print(f"skip {os.path.basename(f)}: {e}", file=sys.stderr)
            continue
        if s:
            out.append(s)
    out.sort(key=lambda s: s["start"] or 0)
    jsave(os.path.join(STATE, "sessions.json"), out)
    return out


def sessions_cached():
    s = jload(os.path.join(STATE, "sessions.json"), None)
    return s if s is not None else scan()


# -------------------------------------------------------------- analysis
def summarize(S):
    T = collections.Counter()
    for s in S:
        for k in ("turns", "inp", "write", "read", "out", "cost", "busts", "bust_waste"):
            T[k] += s[k]
    ctx_all = T["inp"] + T["write"] + T["read"]
    # cost split recomputed from tokens (write split is approximated at 1h price)
    split = {"Cache read": T["read"] * W_READ, "Cache write": T["write"] * W_W1H,
             "Fresh input": T["inp"] * W_IN, "Output": T["out"] * W_OUT}
    tot = sum(split.values()) or 1
    fixed = sum(s["first_ctx"] * s["main_turns"] for s in S)
    med = lambda xs: statistics.median(xs) if xs else 0
    comp_keys = ["system_prompt", "skills", "tool_names", "mcp_instr", "agents"]
    startup = {k: med([s["startup"][k] for s in S if k in s["startup"]]) / CHARS_PER_TOKEN for k in comp_keys}
    hooks = med([sum(s["hook_chars"].values()) for s in S if s["hook_chars"]]) / CHARS_PER_TOKEN
    startup["session_hooks"] = hooks
    first_med = med([s["first_ctx"] for s in S])
    startup["other_builtin"] = max(0, first_med - sum(startup.values()))
    # per-plugin startup cost + use
    pl = collections.defaultdict(lambda: dict(skill_tokens=0.0, hook_tokens=0.0, uses=0, sessions=0))
    latest = [s for s in S if s["skill_chars"]][-5:]
    for name in {n for s in latest for n in s["skill_chars"]}:
        pl[name]["skill_tokens"] = med([s["skill_chars"].get(name, 0) for s in latest]) / CHARS_PER_TOKEN
    for s in S:
        for n, c in s["plugins"].items():
            pl[n]["uses"] += c
            pl[n]["sessions"] += 1
    hook_by = collections.Counter()
    for s in latest:
        for lab, c in s["hook_chars"].items():
            hook_by[lab] += c / max(1, len(latest))
    return dict(
        sessions=len(S), turns=T["turns"], ctx_total=ctx_all, out_total=T["out"],
        cache_hit=T["read"] / ctx_all if ctx_all else 0,
        avg_ctx=ctx_all / T["turns"] if T["turns"] else 0,
        fixed_share=fixed / ctx_all if ctx_all else 0, first_median=first_med,
        split={k: v / tot for k, v in split.items()},
        busts=T["busts"], bust_share=T["bust_waste"] / T["cost"] if T["cost"] else 0,
        startup=startup, plugins=sorted(({"name": n, **v} for n, v in pl.items()),
                                        key=lambda r: -(r["skill_tokens"] + r["hook_tokens"])),
        hooks=[{"label": k, "tokens": v / CHARS_PER_TOKEN} for k, v in hook_by.most_common(8)],
        total_cost=T["cost"])


def reset_share(S, thr):
    tot = sum(s["cost"] for s in S) or 1
    return sum(s["save_units"].get(str(thr), 0) for s in S) / tot


def doctor(S, summ, c):
    f = []
    fm = summ["first_median"]
    if fm >= 50000:
        st = summ["startup"]
        parts = sorted(((k, v) for k, v in st.items() if k != "other_builtin"), key=lambda kv: -kv[1])
        f.append(dict(id="startup", priority=1, lever="diet",
                      title=f"Every session starts at ~{fm/1000:.0f}k tokens, and that is re-read on every turn",
                      evidence=f"{summ['fixed_share']*100:.0f}% of all context tokens you used were this fixed start. "
                               f"Measurable parts: " + ", ".join(f"{k.replace('_',' ')} ~{v/1000:.1f}k" for k, v in parts[:4]) +
                               f"; the rest (~{st['other_builtin']/1000:.0f}k) is built-in tools/prompt that cannot be trimmed here.",
                      action="Disable plugins and connectors you do not use (see the table). User-level skill folders can be parked automatically: `tokenpilot.py apply diet`."))
    long_n = sum(1 for s in S if s["main_turns"] >= 150)
    thr = c["nudge_tokens"]
    share = reset_share(S, thr)
    if long_n or share > 0.02:
        f.append(dict(id="long", priority=1, lever="nudge",
                      title=f"{long_n} very long sessions (150+ turns) carry most of the cost",
                      evidence=f"Rough upper-bound: starting a fresh session once context passes {thr//1000}k could have saved about {share*100:.0f}% of total cost.",
                      action="Install the nudge: it shows YOU a one-line note when context gets big (Claude sees nothing). `tokenpilot.py apply nudge`"))
    if summ["bust_share"] > 0.03:
        f.append(dict(id="busts", priority=2, lever=None,
                      title=f"{summ['busts']} cache busts wasted about {summ['bust_share']*100:.0f}% of cost",
                      evidence="A turn re-wrote most of a large context instead of reading it from cache. Typical causes: pausing >1h between turns, /compact, switching model, adding/removing plugins or connectors mid-session.",
                      action="Avoid changing plugins/connectors mid-session; start a new session instead of resuming after long breaks."))
    unused = [p for p in summ["plugins"] if p["uses"] == 0 and not p["name"].startswith("(")
              and (p["skill_tokens"] + p["hook_tokens"]) > 300]
    if unused:
        f.append(dict(id="unused", priority=2, lever="diet",
                      title=f"{len(unused)} plugins load into every session but were never used in your history",
                      evidence=", ".join(f"{p['name']} (~{p['skill_tokens']/1000:.1f}k)" for p in unused[:6]),
                      action="Turn these off in the Claude app's plugin settings if you do not need them. Re-check the dashboard afterwards."))
    if summ["out_total"] and summ["split"]["Output"] < 0.15:
        f.append(dict(id="output", priority=3, lever=None,
                      title="Output is a small part of your cost - no need to force short answers",
                      evidence=f"Output is {summ['split']['Output']*100:.0f}% of cost. Leaving Claude's style alone costs you little.",
                      action="Nothing to do."))
    return sorted(f, key=lambda x: x["priority"])


# --------------------------------------------------------------- levers
def ledger():
    return jload(os.path.join(STATE, "levers.json"), [])


def backup(path):
    os.makedirs(os.path.join(STATE, "backups"), exist_ok=True)
    if os.path.exists(path):
        dst = os.path.join(STATE, "backups", f"{os.path.basename(path)}.{int(dt.datetime.now().timestamp())}")
        shutil.copy2(path, dst)
        return dst


def hook_cmd():
    return f'"{sys.executable}" "{os.path.abspath(__file__)}" nudge'.replace("\\", "/")


def is_ours(h):
    return "tokenpilot.py" in str(h.get("command", "")) and " nudge" in str(h.get("command", ""))


def lever_active(name):
    return any(l["lever"] == name and l["status"] == "active" for l in ledger())


def record(name, details):
    L = ledger()
    L.append(dict(lever=name, applied_at=dt.datetime.now().timestamp(), status="active", details=details))
    jsave(os.path.join(STATE, "levers.json"), L)


def apply_nudge(yes):
    s = jload(SETTINGS, {})
    stop = (s.setdefault("hooks", {})).setdefault("Stop", [])
    if any(is_ours(h) for e in stop for h in e.get("hooks", [])):
        print("nudge: already installed"); return False
    print(f"nudge: will add a Stop hook to {SETTINGS}\n  command: {hook_cmd()}\n  effect : prints a one-line note to you when context passes the limit; Claude gets no extra text.")
    if not yes:
        print("  (dry run - add --yes to apply)"); return False
    b = backup(SETTINGS)
    stop.append({"hooks": [{"type": "command", "command": hook_cmd()}]})
    jsave(SETTINGS, s)
    record("nudge", {"backup": b})
    print(f"  applied. backup: {b}"); return True


def apply_diet(yes, only):
    if not os.path.isdir(USER_SKILLS):
        print("diet: no user-level skills folder"); return False
    used = collections.Counter()
    for s in sessions_cached():
        for t, n in s["plugins"].items():
            used[t] += n
    names = [d for d in sorted(os.listdir(USER_SKILLS)) if os.path.isdir(os.path.join(USER_SKILLS, d))]
    print("diet: user-level skill folders (each is listed to Claude at every session start):")
    for n in names:
        print(f"  - {n}")
    print("  Plugin skills (e.g. zizi-skills, vercel) are managed by the Claude app: disable them there.")
    if not only:
        print("  Choose which to park: apply diet --only name1,name2 [--yes]"); return False
    pick = [n for n in only if n in names]
    if not pick:
        print("  none of those names exist"); return False
    park = os.path.join(STATE, "parked-skills")
    print(f"  will move to {park}: {', '.join(pick)}")
    if not yes:
        print("  (dry run - add --yes to apply)"); return False
    os.makedirs(park, exist_ok=True)
    moved = []
    for n in pick:
        shutil.move(os.path.join(USER_SKILLS, n), os.path.join(park, n)); moved.append(n)
    record("diet", {"moved": moved})
    print("  applied."); return True


def apply_skill(yes):
    dst = os.path.join(os.path.dirname(USER_SKILLS), "skills", "token-pilot")
    src = os.path.join(HERE, "skills", "token-pilot")
    print(f"skill: copy {src} -> {dst}  (adds one short skill description to every session)")
    if os.path.exists(dst):
        print("  already installed"); return False
    if not yes:
        print("  (dry run - add --yes to apply)"); return False
    shutil.copytree(src, dst)
    for fn in ("tokenpilot.py", "dashboard_template.html", "demo_data.py"):
        shutil.copy2(os.path.join(HERE, fn), os.path.join(dst, fn))
    record("skill", {"path": dst})
    print("  applied."); return True


def rollback(name):
    L = ledger()
    hit = [l for l in L if l["lever"] == name and l["status"] == "active"]
    if not hit:
        print(f"{name}: nothing to roll back"); return False
    for l in hit:
        if name == "nudge":
            s = jload(SETTINGS, {})
            hooks = s.get("hooks") or {}
            stop = hooks.get("Stop", [])
            for e in stop:
                e["hooks"] = [h for h in e.get("hooks", []) if not is_ours(h)]
            stop = [e for e in stop if e.get("hooks")]
            if stop:
                hooks["Stop"] = stop
            else:
                hooks.pop("Stop", None)
            if hooks:
                s["hooks"] = hooks
            else:
                s.pop("hooks", None)
            backup(SETTINGS); jsave(SETTINGS, s)
        elif name == "diet":
            for n in l["details"].get("moved", []):
                src = os.path.join(STATE, "parked-skills", n)
                if os.path.isdir(src) and not os.path.exists(os.path.join(USER_SKILLS, n)):
                    shutil.move(src, os.path.join(USER_SKILLS, n))
        elif name == "skill":
            shutil.rmtree(l["details"].get("path", ""), ignore_errors=True)
        elif name == "auto":
            save_cfg(auto_daily=False)
        l["status"] = "rolled_back"; l["rolled_back_at"] = dt.datetime.now().timestamp()
    jsave(os.path.join(STATE, "levers.json"), L)
    print(f"{name}: rolled back"); return True


# ------------------------------------------------------------- compare
def compare(S, c):
    out = []
    for l in ledger():
        if l["status"] != "active" or l["lever"] not in METRIC:
            continue
        m = METRIC[l["lever"]]
        ok = [s for s in S if s["start"] and s["turns"] >= c["min_turns"]]
        before = [s[m] for s in ok if s["start"] < l["applied_at"]]
        after = [s[m] for s in ok if s["start"] >= l["applied_at"]]
        row = dict(lever=l["lever"], applied_at=l["applied_at"], metric=m, n_before=len(before), n_after=len(after),
                   before=statistics.mean(before) if before else None, after=statistics.mean(after) if after else None)
        if len(after) < c["min_sessions_after"] or not before:
            row.update(verdict="collecting", change=None)
        else:
            ch = (row["after"] - row["before"]) / row["before"] if row["before"] else 0
            v = "better" if ch <= -c["change_threshold"] else "worse" if ch >= c["change_threshold"] else "no clear change"
            row.update(verdict=v, change=ch)
        out.append(row)
    return out


# ----------------------------------------------------------- dashboard
def build_dashboard(open_it=False, quiet=False, demo=False):
    S = scan()
    c = cfg()
    summ = summarize(S) if S else None
    if not S:
        print("no sessions found in", PROJECTS); return
    try:
        autolog = open(os.path.join(STATE, "autopilot.log"), encoding="utf8").read().splitlines()[-8:]
    except OSError:
        autolog = []
    top = sorted(S, key=lambda s: -s["cost"])[:12]
    pack = dict(
        generated=dt.datetime.now().isoformat(timespec="minutes"),
        range=[min(s["start"] for s in S if s["start"]), max(s["end"] for s in S if s["end"])],
        summary=summ, findings=[dict(f, applied=f.get("lever") == "nudge" and lever_active("nudge")) for f in doctor(S, summ, c)], compare=compare(S, c), levers=ledger(),
        top=[{k: s[k] for k in ("id", "project", "turns", "first_ctx", "median_ctx", "peak_ctx", "cost", "busts", "curve", "curve_step", "start")} for s in top],
        total_cost=summ["total_cost"], nudge=c["nudge_tokens"], demo=demo, autolog=autolog,
        auto_on=bool(c["auto_daily"]))
    ensure_state()
    jsave(os.path.join(STATE, "data.json"), pack)
    tpl = open(os.path.join(HERE, "dashboard_template.html"), encoding="utf8").read()
    blob = json.dumps(pack, ensure_ascii=False).replace("</", "<\\/")
    html = tpl.replace("/*__DATA__*/null", blob)
    out = os.path.join(STATE, "dashboard.html")
    open(out, "w", encoding="utf8").write(html)
    if not quiet:
        print(out)
    if open_it:
        webbrowser.open("file:///" + out.replace("\\", "/"))
    return out


# ------------------------------------------------------------- autopilot
def tune_threshold(S):
    """Heuristic: nudge when context is ~200k above your usual session start, kept within 150k-400k."""
    firsts = [s["first_ctx"] for s in S if s["turns"] >= 5]
    if not firsts:
        return None
    raw = statistics.median(firsts) + 200000
    return int(min(400000, max(150000, round(raw / 50000) * 50000)))


def save_cfg(**kw):
    c = jload(os.path.join(STATE, "config.json"), {})
    c.update(kw)
    jsave(os.path.join(STATE, "config.json"), c)


def apply_auto(yes):
    print("auto: once a day (from the Stop hook) token-pilot rescans, rolls back any change that measures worse,\n"
          "      and tunes the nudge limit to your session sizes. It only touches levers listed in auto_apply.")
    if cfg()["auto_daily"]:
        print("  already on"); return False
    if not yes:
        print("  (dry run - add --yes to apply; installs the nudge hook too if missing)"); return False
    if not lever_active("nudge"):
        apply_nudge(True)
    save_cfg(auto_daily=True)
    record("auto", {})
    print("  applied."); return True


def autopilot(yes, quiet=False):
    """Returns the list of things it actually changed (empty in a dry run)."""
    c = cfg()
    S = scan()
    summ = summarize(S)
    log, changed = [], []
    for r in compare(S, c):
        if r["verdict"] == "worse":
            msg = f"lever '{r['lever']}' made things worse ({r['change']*100:+.0f}% on {r['metric']}) -> rolled back"
            log.append(msg)
            if yes:
                rollback(r["lever"]); changed.append(msg)
    applied = {l["lever"] for l in ledger() if l["status"] == "active"}
    for f in doctor(S, summ, c):
        lv = f.get("lever")
        if lv in c["auto_apply"] and lv not in applied:
            log.append(f"{'applied' if yes else 'would apply'} safe lever '{lv}' ({f['title']})")
            if yes and lv == "nudge" and apply_nudge(True):
                changed.append(f"installed {lv}")
        elif lv and lv not in c["auto_apply"] and lv not in applied:
            log.append(f"suggestion needs YOUR decision: {lv} - {f['title']}")
    if c["auto_tune"] and "nudge" in applied:
        t = tune_threshold(S)
        if t and abs(t - c["nudge_tokens"]) >= 50000:
            msg = f"nudge limit {c['nudge_tokens']//1000}k -> {t//1000}k (your sessions start at ~{summ['first_median']//1000}k)"
            log.append(("tuned " if yes else "would tune ") + msg)
            if yes:
                save_cfg(nudge_tokens=t); changed.append("tuned " + msg)
    build_dashboard(quiet=quiet)
    stamp = dt.datetime.now().isoformat(timespec="minutes")
    ensure_state()
    with open(os.path.join(STATE, "autopilot.log"), "a", encoding="utf8") as fh:
        for ln in log or ["checked - nothing to do"]:
            fh.write(f"{stamp} {'ACT' if yes else 'DRY'} {ln}\n")
    if not quiet:
        print("\n".join(log) or "nothing to do")
        if not yes:
            print("(dry run - add --yes to let autopilot act)")
    return changed


# ----------------------------------------------------------------- demo
def demo(open_it=False):
    """Build the dashboard from synthetic sessions in a temp folder. Reads and writes nothing of yours."""
    global PROJECTS, STATE
    sys.path.insert(0, HERE)
    import demo_data
    root = os.path.join(tempfile.gettempdir(), "token-pilot-demo")
    shutil.rmtree(root, ignore_errors=True)
    PROJECTS, STATE = os.path.join(root, "projects"), os.path.join(root, "state")
    demo_data.generate(PROJECTS, STATE)
    out = build_dashboard(open_it, demo=True)
    print("This dashboard uses SYNTHETIC data. Nothing of yours was read or changed.")
    return out


# ----------------------------------------------------------------- hook
def nudge():
    try:
        inp = json.loads(sys.stdin.read() or "{}")
        path = inp.get("transcript_path")
        if not path or not os.path.exists(path):
            return
        with open(path, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 400000))
            tail = f.read().decode("utf8", "replace").splitlines()
        ctx = None
        for ln in reversed(tail):
            try:
                o = json.loads(ln)
            except Exception:
                continue
            u = (o.get("message") or {}).get("usage")
            if o.get("type") == "assistant" and u and not o.get("isSidechain"):
                ctx = u.get("input_tokens", 0) + u.get("cache_creation_input_tokens", 0) + u.get("cache_read_input_tokens", 0)
                break
        c = cfg()
        notes = []
        st_path = os.path.join(STATE, "nudged.json")
        st = jload(st_path, {})
        sid = inp.get("session_id", "?")
        if ctx and ctx >= c["nudge_tokens"] and ctx - st.get(sid, 0) >= 100000:
            st[sid] = ctx
            notes.append(f"context is ~{ctx//1000}k tokens and is re-read every turn. "
                         "Time to wrap up: type /handoff, then open a new session and say 'continue'.")
        if c["auto_daily"] and dt.datetime.now().timestamp() - st.get("_auto", 0) > 86400:
            st["_auto"] = dt.datetime.now().timestamp()
            ensure_state(); jsave(st_path, st)  # stamp first so a crash cannot retrigger it every turn
            with contextlib.redirect_stdout(io.StringIO()):
                changed = autopilot(True, quiet=True)
            notes += [f"auto-check: {x}" for x in changed]
        if notes:
            ensure_state(); jsave(st_path, st)
            print(json.dumps({"systemMessage": "token-pilot: " + " | ".join(notes)}))
    except Exception:
        return  # a hook must never break your session


# ------------------------------------------------------------------ cli
def main(argv=None):
    ap = argparse.ArgumentParser(prog="tokenpilot", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("scan")
    sub.add_parser("doctor")
    d = sub.add_parser("dashboard"); d.add_argument("--open", action="store_true")
    a = sub.add_parser("apply"); a.add_argument("lever", choices=["nudge", "diet", "skill", "auto"])
    a.add_argument("--yes", action="store_true"); a.add_argument("--only", default="")
    r = sub.add_parser("rollback"); r.add_argument("lever", choices=["nudge", "diet", "skill", "auto"])
    sub.add_parser("compare")
    dm = sub.add_parser("demo", help="build a dashboard from synthetic data (touches nothing of yours)")
    dm.add_argument("--open", action="store_true")
    ap2 = sub.add_parser("autopilot"); ap2.add_argument("--yes", action="store_true")
    sub.add_parser("nudge")
    args = ap.parse_args(argv)
    if args.cmd == "nudge":
        return nudge()
    if args.cmd == "scan":
        S = scan(); print(f"{len(S)} sessions -> {os.path.join(STATE, 'sessions.json')}")
    elif args.cmd == "doctor":
        S = sessions_cached(); summ = summarize(S)
        print(f"sessions {summ['sessions']}  turns {summ['turns']}  cache hit {summ['cache_hit']*100:.1f}%  start ~{summ['first_median']/1000:.0f}k")
        for f in doctor(S, summ, cfg()):
            print(f"\n[{f['priority']}] {f['title']}\n    why : {f['evidence']}\n    what: {f['action']}")
    elif args.cmd == "dashboard":
        build_dashboard(args.open)
    elif args.cmd == "apply":
        only = [x.strip() for x in args.only.split(",") if x.strip()]
        {"nudge": lambda: apply_nudge(args.yes), "diet": lambda: apply_diet(args.yes, only),
         "skill": lambda: apply_skill(args.yes), "auto": lambda: apply_auto(args.yes)}[args.lever]()
    elif args.cmd == "rollback":
        rollback(args.lever)
    elif args.cmd == "demo":
        demo(args.open)
    elif args.cmd == "compare":
        rows = compare(sessions_cached(), cfg())
        for r_ in rows or []:
            print(r_)
        if not rows:
            print("no active levers with a metric yet")
    elif args.cmd == "autopilot":
        autopilot(args.yes)


if __name__ == "__main__":
    main()
