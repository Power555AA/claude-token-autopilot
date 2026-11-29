import io, json, os, sys, tempfile, unittest, contextlib, importlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def turn(rid, ctx_read, ctx_write, out=100, ts="2026-11-01T10:00:00Z", side=False):
    return {"type": "assistant", "requestId": rid, "timestamp": ts, "isSidechain": side,
            "message": {"content": [{"type": "text", "text": "x"}],
                        "usage": {"input_tokens": 2, "cache_creation_input_tokens": ctx_write,
                                  "cache_read_input_tokens": ctx_read, "output_tokens": out}}}


def write_session(root, project, name, rows):
    d = os.path.join(root, project)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, name + ".jsonl"), "w", encoding="utf8") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.env = {"TOKENPILOT_PROJECTS": os.path.join(self.tmp, "proj"), "TOKENPILOT_SETTINGS": os.path.join(self.tmp, "settings.json"),
                    "TOKENPILOT_HOME": os.path.join(self.tmp, "state"), "TOKENPILOT_SKILLS": os.path.join(self.tmp, "skills")}
        os.environ.update(self.env)
        import tokenpilot
        self.t = importlib.reload(tokenpilot)


class TestScan(Base):
    def test_cache_bust_and_cost(self):
        rows = [turn("a", 0, 30000), turn("b", 30000, 1000), turn("c", 0, 31000), turn("d", 31000, 500)]
        write_session(self.env["TOKENPILOT_PROJECTS"], "p1", "s1", rows)
        S = self.t.scan()
        self.assertEqual(len(S), 1)
        s = S[0]
        self.assertEqual(s["turns"], 4)
        self.assertEqual(s["busts"], 1)  # turn c re-wrote 31k after a 31k context
        self.assertEqual(s["first_ctx"], 30002)

    def test_duplicate_request_blocks_counted_once(self):
        rows = [turn("a", 0, 30000, out=10), turn("a", 0, 30000, out=50), turn("b", 30000, 100)]
        write_session(self.env["TOKENPILOT_PROJECTS"], "p1", "s1", rows)
        s = self.t.scan()[0]
        self.assertEqual(s["turns"], 2)
        self.assertEqual(s["out"], 150)

    def test_no_message_text_is_stored(self):
        rows = [turn("a", 0, 30000)]
        rows[0]["message"]["content"][0]["text"] = "SECRET-PHRASE"
        write_session(self.env["TOKENPILOT_PROJECTS"], "p1", "s1", rows)
        self.t.scan()
        blob = open(os.path.join(self.env["TOKENPILOT_HOME"], "sessions.json"), encoding="utf8").read()
        self.assertNotIn("SECRET-PHRASE", blob)


class TestCompare(Base):
    def test_verdicts(self):
        base = 1_700_000_000.0
        S = [dict(start=base + i, turns=10, cost_per_turn=100.0, first_ctx=100000) for i in range(3)]
        S += [dict(start=base + 1000 + i, turns=10, cost_per_turn=60.0, first_ctx=100000) for i in range(3)]
        os.makedirs(self.env["TOKENPILOT_HOME"], exist_ok=True)
        self.t.jsave(os.path.join(self.env["TOKENPILOT_HOME"], "levers.json"),
                     [dict(lever="nudge", applied_at=base + 500, status="active", details={})])
        r = self.t.compare(S, self.t.cfg())[0]
        self.assertEqual(r["verdict"], "better")
        S2 = S[:4]  # only one session after -> not enough data
        self.assertEqual(self.t.compare(S2, self.t.cfg())[0]["verdict"], "collecting")


class TestLevers(Base):
    def test_nudge_apply_is_dry_by_default_and_reversible(self):
        orig = {"permissions": {"allow": ["Bash(ls)"]}, "enableWorkflows": True}
        json.dump(orig, open(self.env["TOKENPILOT_SETTINGS"], "w"))
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertFalse(self.t.apply_nudge(False))
        self.assertEqual(json.load(open(self.env["TOKENPILOT_SETTINGS"])), orig)  # untouched
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertTrue(self.t.apply_nudge(True))
        s = json.load(open(self.env["TOKENPILOT_SETTINGS"]))
        self.assertEqual(s["permissions"], orig["permissions"])  # other keys preserved
        self.assertIn("nudge", s["hooks"]["Stop"][0]["hooks"][0]["command"])
        with contextlib.redirect_stdout(io.StringIO()):
            self.t.rollback("nudge")
        self.assertEqual(json.load(open(self.env["TOKENPILOT_SETTINGS"])), orig)  # back to original

    def test_diet_parks_and_restores_skill_folder(self):
        os.makedirs(os.path.join(self.env["TOKENPILOT_SKILLS"], "demo"))
        with contextlib.redirect_stdout(io.StringIO()):
            self.t.apply_diet(True, ["demo"])
        self.assertFalse(os.path.exists(os.path.join(self.env["TOKENPILOT_SKILLS"], "demo")))
        with contextlib.redirect_stdout(io.StringIO()):
            self.t.rollback("diet")
        self.assertTrue(os.path.exists(os.path.join(self.env["TOKENPILOT_SKILLS"], "demo")))


class TestNudgeHook(Base):
    def run_hook(self, ctx):
        p = os.path.join(self.tmp, "t.jsonl")
        with open(p, "w") as f:
            f.write(json.dumps(turn("a", ctx, 0)) + "\n")
        sys.stdin = io.StringIO(json.dumps({"transcript_path": p, "session_id": "s"}))
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.t.nudge()
        sys.stdin = sys.__stdin__
        return buf.getvalue()

    def test_silent_below_limit_and_once_above(self):
        self.assertEqual(self.run_hook(100000), "")
        out = self.run_hook(350000)
        self.assertIn("systemMessage", out)
        self.assertEqual(self.run_hook(360000), "")  # not repeated until +100k


class TestAuto(Base):
    def test_tune_threshold_is_clamped(self):
        self.assertEqual(self.t.tune_threshold([dict(first_ctx=100000, turns=10)]), 300000)
        self.assertEqual(self.t.tune_threshold([dict(first_ctx=20000, turns=10)]), 200000)
        self.assertEqual(self.t.tune_threshold([dict(first_ctx=900000, turns=10)]), 400000)
        self.assertIsNone(self.t.tune_threshold([]))

    def test_apply_auto_installs_hook_and_rolls_back(self):
        json.dump({}, open(self.env["TOKENPILOT_SETTINGS"], "w"))
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertTrue(self.t.apply_auto(True))
        self.assertTrue(self.t.cfg()["auto_daily"])
        self.assertTrue(self.t.lever_active("nudge"))
        with contextlib.redirect_stdout(io.StringIO()):
            self.t.rollback("auto")
        self.assertFalse(self.t.cfg()["auto_daily"])

    def test_autopilot_rolls_back_a_lever_that_measures_worse(self):
        base = 1_700_000_000.0
        for i in range(3):  # cheap sessions before, expensive after
            write_session(self.env["TOKENPILOT_PROJECTS"], "p", f"b{i}", [turn(f"b{i}-{k}", 1000, 1000, ts="2023-11-14T22:13:20Z") for k in range(6)])
        for i in range(3):
            write_session(self.env["TOKENPILOT_PROJECTS"], "p", f"a{i}", [turn(f"a{i}-{k}", 90000, 1000, ts="2023-11-15T22:13:20Z") for k in range(6)])
        os.makedirs(self.env["TOKENPILOT_HOME"], exist_ok=True)
        json.dump({}, open(self.env["TOKENPILOT_SETTINGS"], "w"))
        self.t.jsave(os.path.join(self.env["TOKENPILOT_HOME"], "levers.json"),
                     [dict(lever="nudge", applied_at=1_700_040_000.0, status="active", details={})])
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(self.t.autopilot(False), [])          # dry run changes nothing
            changed = self.t.autopilot(True, quiet=True)
        self.assertTrue(any("rolled back" in c for c in changed))
        self.assertFalse(self.t.lever_active("nudge"))


class TestDemo(Base):
    def test_demo_builds_and_is_labelled_synthetic(self):
        with contextlib.redirect_stdout(io.StringIO()):
            out = self.t.demo()
        html = open(out, encoding="utf8").read()
        self.assertIn('"demo": true', html)
        self.assertIn("nudge", html)


class TestDashboardJS(Base):
    @unittest.skipUnless(__import__("shutil").which("node"), "node not installed")
    def test_generated_dashboard_script_parses(self):
        import re, subprocess
        with contextlib.redirect_stdout(io.StringIO()):
            out = self.t.demo()
        html = open(out, encoding="utf8").read()
        js = re.findall(r"<script>(.*?)</script>", html, re.S)[0]
        path = os.path.join(self.tmp, "dash.js")
        open(path, "w", encoding="utf8").write(js)
        r = subprocess.run(["node", "--check", path], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)


if __name__ == "__main__":
    unittest.main()
