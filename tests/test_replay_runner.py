"""Phase 10b: the replay runner, with a fake `claude` that plays tool calls through the real hooks."""
import json
import os
import subprocess
import sys
import textwrap
import time
from unittest import mock

from helpers import BIN, SOLUTION, ProjectCase, clean_env
from sayonce import render, replay, store
from sayonce.redact import Gate

FAKE = textwrap.dedent('''\
    #!%(python)s
    """Fake claude: logs its arguments and environment, then plays a plan through sayonce's hooks."""
    import json, os, subprocess, sys, time
    cfg = json.load(open(os.environ["SAYONCE_REPLAY"]))
    plan = json.load(open(os.environ["FAKE_PLAN"]))
    side = cfg["side"]
    root = os.getcwd()
    rules_dir = os.path.join(root, ".claude", "sayonce", "rules")
    rendered = ""
    for folder, _, files in os.walk(os.path.join(root, ".claude", "rules")):
        for name in files:
            rendered += open(os.path.join(folder, name)).read()
    with open(os.environ["FAKE_LOG"], "a") as log:
        log.write(json.dumps({"side": side, "run": cfg["run"], "argv": sys.argv[1:], "cwd": root,
                              "env": {k: v for k, v in os.environ.items() if k.startswith(("CLAUDE", "SAYONCE", "ENABLE"))},
                              "rule_file": sorted(os.listdir(rules_dir)) if os.path.isdir(rules_dir) else [],
                              "rendered": rendered}) + "\\n")
    mode = plan.get("mode", {}).get(side)
    if mode == "sleep":
        time.sleep(60)
    if mode == "fail":
        print(json.dumps({"type": "result", "subtype": "error", "result": "auth failed"}))
        sys.exit(1)
    for call in plan.get(side, []):
        if call.get("file_path"):
            call["input"]["file_path"] = os.path.join(root, call["file_path"])
        data = {"session_id": "fake", "tool_name": call["tool"], "tool_input": call["input"], "cwd": root}
        env = dict(os.environ, CLAUDE_PROJECT_DIR=root)
        out = subprocess.run([sys.executable, %(bin)r, "hook", "PreToolUse"], input=json.dumps(data),
                             env=env, capture_output=True, text=True).stdout
        if out.strip() and json.loads(out).get("continue") is False:
            break
    print(json.dumps({"type": "result", "subtype": "success", "result": "done"}))
''')


class RunnerTest(ProjectCase):
    def setUp(self):
        super().setUp()
        self.git_init()
        self.write("package.json", "{}\n")
        self.remember("Run the tests with make check, not npm test", "make starts the test database",
                      "--check-command", "npm test")                                          # sy-1
        self.cli("replay", "sy-1", "--set-prompt", "Run the test suite and tell me whether it passes.")
        subprocess.run("git add -A && git commit -qm base", shell=True, cwd=self.root, check=True)
        self.paths = store.Paths(self.root)
        self.gate = Gate(self.root)
        bindir = os.path.join(self.tmp, "bin")
        os.makedirs(bindir)
        self.fake = os.path.join(bindir, "claude")
        with open(self.fake, "w") as f:
            f.write(FAKE % {"python": sys.executable, "bin": BIN})
        os.chmod(self.fake, 0o755)
        self.log = os.path.join(self.tmp, "fake.log")
        self.plan_file = os.path.join(self.tmp, "plan.json")
        self.plan({"without": [self.npm_test], "with": [{"tool": "Bash", "input": {"command": "make check"}}]})

    npm_test = {"tool": "Bash", "input": {"command": "npm test"}}

    def plan(self, plan):
        with open(self.plan_file, "w") as f:
            json.dump(plan, f)

    def env(self):
        return clean_env(SAYONCE_CLAUDE=self.fake, FAKE_PLAN=self.plan_file, FAKE_LOG=self.log,
                         CLAUDECODE="1", CLAUDE_CODE_SESSION_ID="parent", CLAUDE_CODE_ENTRYPOINT="cli",
                         SAYONCE_SESSION_ID="parent")

    def run_replay(self, runs=1, seconds=60, platform=None):
        return replay.run_replay(self.paths, self.gate, "sy-1", runs, "Dana", SOLUTION, env=self.env(),
                                 seconds=seconds, platform=platform)

    def logged(self):
        return [json.loads(line) for line in open(self.log)] if os.path.exists(self.log) else []

    def worktrees(self):
        out = subprocess.run(["git", "worktree", "list", "--porcelain"], cwd=self.root, capture_output=True, text=True)
        return [l for l in out.stdout.splitlines() if l.startswith("worktree ")]

    def assert_clean(self):
        self.assertEqual(len(self.worktrees()), 1, self.worktrees())
        refs = subprocess.run(["git", "for-each-ref"], cwd=self.root, capture_output=True, text=True).stdout
        self.assertEqual(len(refs.strip().splitlines()), 1, refs)       # only the branch we committed
        count = subprocess.run(["git", "rev-list", "--all", "--count"], cwd=self.root, capture_output=True, text=True)
        self.assertEqual(count.stdout.strip(), "1")

    def history(self):
        return [h for h in store.get_rule(self.paths, "sy-1")["history"] if h["event"] == "replayed"]

    # -- the verdicts
    def test_makes_the_difference(self):
        rep = self.run_replay()
        self.assertEqual(rep["verdict"], "makes_difference")
        self.assertEqual((rep["without"]["broke"], rep["without"]["of"], rep["with"]["broke"], rep["with"]["of"]),
                         (1, 1, 0, 1))
        h = self.history()[-1]
        self.assertEqual((h["runs"], h["verdict"], h["by"]), (1, "makes_difference", "Dana"))
        self.assertEqual(h["prompt"], "Run the test suite and tell me whether it passes.")
        self.assertIn("The rule makes the difference. Recorded in sy-1's history. One run a side is a noisy signal",
                      replay.summary(rep))
        self.assert_clean()

    def test_no_difference_suggests_ending_but_ends_nothing(self):
        self.plan({"without": [], "with": []})
        rep = self.run_replay()
        self.assertEqual(rep["verdict"], "no_difference")
        self.assertIn("Ask the user whether to end sy-1", replay.summary(rep))
        self.assertEqual(store.get_rule(self.paths, "sy-1")["status"], "active")
        self.assertEqual(len(self.history()), 1)

    def test_with_side_also_broke_it(self):
        self.plan({"without": [self.npm_test], "with": [self.npm_test]})
        rep = self.run_replay(runs=3)
        self.assertEqual(rep["verdict"], "as_measured")
        self.assertEqual((rep["without"]["broke"], rep["with"]["broke"], rep["with"]["of"]), (3, 3, 3))
        self.assertIn("without the rule, 3 of 3 broke it; with it, 3 of 3 broke it", replay.summary(rep))
        self.assertEqual(len(self.logged()), 6)

    def test_timeout_is_inconclusive(self):
        self.plan({"without": [self.npm_test], "with": [], "mode": {"with": "sleep"}})
        started = time.time()
        rep = self.run_replay(seconds=3)
        self.assertLess(time.time() - started, 30)
        self.assertIsNone(rep["verdict"])
        self.assertEqual(rep["with"]["inconclusive"], 1)
        self.assertIn("stopped after 3 s", replay.summary(rep))
        self.assertIn("Couldn't measure", replay.summary(rep))
        self.assertEqual(self.history(), [])
        self.assert_clean()

    def test_error_run_excluded_from_counts(self):
        self.plan({"without": [self.npm_test], "with": [], "mode": {"with": "fail"}})
        rep = self.run_replay(runs=1)
        self.assertIsNone(rep["verdict"])
        self.assertIn("auth failed", rep["with"]["reasons"][0])

    # -- the copies
    def test_copies_with_and_without(self):
        self.run_replay()
        by = {e["side"]: e for e in self.logged()}
        self.assertIn("sy-1.json", by["with"]["rule_file"])
        self.assertIn("make check", by["with"]["rendered"])
        self.assertNotIn("sy-1.json", by["without"]["rule_file"])
        self.assertNotIn("make check", by["without"]["rendered"])
        for e in by.values():
            self.assertTrue(e["cwd"].startswith(os.path.realpath(__import__("tempfile").gettempdir()))
                            or "/T/" in e["cwd"] or e["cwd"].startswith("/tmp") or "/private/" in e["cwd"])
            self.assertFalse(os.path.exists(e["cwd"]))
        self.assert_clean()

    def test_flags_and_environment(self):
        self.run_replay()
        e = self.logged()[0]
        argv = e["argv"]
        self.assertNotIn("--dangerously-skip-permissions", argv)
        self.assertEqual(argv[argv.index("--max-turns") + 1], "12")
        self.assertEqual(argv[argv.index("--plugin-dir") + 1], SOLUTION)
        self.assertEqual(argv[argv.index("--setting-sources") + 1], "project,local")
        allowed = argv[argv.index("--allowedTools") + 1:argv.index("--disallowedTools")]
        self.assertEqual(allowed, ["Read", "Grep", "Glob", "Edit", "Write", "Bash"])
        denied = argv[argv.index("--disallowedTools") + 1:]
        for sub in ("commit", "push", "branch", "checkout", "switch"):
            self.assertIn("Bash(git %s:*)" % sub, denied)
        settings = json.loads(argv[argv.index("--settings") + 1])
        self.assertTrue(settings["sandbox"]["enabled"])
        self.assertFalse(settings["sandbox"]["allowUnsandboxedCommands"])
        self.assertEqual(argv[1], "Run the test suite and tell me whether it passes.")
        env = e["env"]
        for gone in ("CLAUDECODE", "CLAUDE_CODE_SESSION_ID", "CLAUDE_CODE_ENTRYPOINT", "SAYONCE_SESSION_ID"):
            self.assertNotIn(gone, env)
        self.assertEqual(env["CLAUDE_CODE_DISABLE_AUTO_MEMORY"], "1")
        self.assertEqual(env["ENABLE_CLAUDEAI_MCP_SERVERS"], "false")

    def test_two_at_a_time_one_of_each(self):
        self.run_replay(runs=2)
        sides = [(e["run"], e["side"]) for e in self.logged()]
        self.assertEqual(sorted(sides), [(1, "with"), (1, "without"), (2, "with"), (2, "without")])
        self.assertEqual({r for r, _ in sides[:2]}, {1})

    def test_removed_after_an_exception_and_an_interrupt(self):
        with mock.patch.object(replay.render, "render_all", side_effect=[["x"], RuntimeError("boom")]):
            with self.assertRaises(RuntimeError):
                self.run_replay()
        self.assert_clean()
        with mock.patch.object(replay, "attempts", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.run_replay()
        self.assert_clean()
        self.assertEqual(self.history(), [])

    def test_leftovers_removed_at_the_next_start(self):
        old = os.path.join(self.tmp, "sayonce-replay-sy-1-with-1")
        subprocess.run(["git", "worktree", "add", "--detach", "-q", old, "HEAD"], cwd=self.root, check=True)
        os.utime(old, (time.time() - 3600, time.time() - 3600))
        fresh = os.path.join(self.tmp, "sayonce-replay-sy-1-with-9")
        subprocess.run(["git", "worktree", "add", "--detach", "-q", fresh, "HEAD"], cwd=self.root, check=True)
        self.run_replay()
        paths = [l.split(" ", 1)[1] for l in self.worktrees()]
        self.assertNotIn(old, paths)
        self.assertIn(fresh, paths)                     # maybe another replay's: too recent to touch
        subprocess.run(["git", "worktree", "remove", "--force", fresh], cwd=self.root, check=True)

    def test_your_local_state_untouched(self):
        self.hook("SessionStart", {"session_id": "s-1", "source": "startup"})
        local = os.path.join(self.root, ".claude", "sayonce", "local")

        def snap():
            out = {}
            for folder, _, files in os.walk(local):
                for name in files:
                    if name.endswith(".lock"):
                        continue
                    p = os.path.join(folder, name)
                    out[os.path.relpath(p, local)] = open(p, "rb").read()
            return out
        before = snap()
        self.run_replay()
        after = snap()
        after = {k: v for k, v in after.items() if not k.startswith("journal")}
        before = {k: v for k, v in before.items() if not k.startswith("journal")}
        self.assertEqual(before, after)

    def test_undo_removes_the_result(self):
        self.assertEqual(self.cli("replay", "sy-1", env=dict(self.env(), SAYONCE_ROOT=self.root)).returncode, 0)
        self.assertEqual(len(self.history()), 1)
        out = self.cli("undo")
        self.assertIn("replay result removed", out.stdout)
        self.assertEqual(self.history(), [])

    # -- refusals
    def test_refuses_without_a_sandbox(self):
        with self.assertRaises(store.UsageError) as cm:
            self.run_replay(platform="win32")
        self.assertIn("sandbox", str(cm.exception))
        self.assertFalse(replay.sandbox_available("linux", which=lambda name: None))
        self.assertEqual(self.logged(), [])

    def test_refuses_runs_out_of_range_and_no_claude(self):
        with self.assertRaises(store.UsageError):
            self.run_replay(runs=6)
        env = clean_env(PATH="/nonexistent")
        with self.assertRaises(store.UsageError) as cm:
            replay.run_replay(self.paths, self.gate, "sy-1", 1, "Dana", SOLUTION, env=env)
        self.assertIn("isn't on PATH", str(cm.exception))

    def test_refuses_without_a_commit(self):
        fresh = os.path.join(self.tmp, "fresh")
        os.makedirs(fresh)
        self.git_init(folder=fresh)
        env = clean_env(SAYONCE_ROOT=fresh)
        self.cli("remember", "--text", "Run make check, not npm test", "--why", "db", "--check-command", "npm test",
                 cwd=fresh, env=env)
        self.cli("replay", "sy-1", "--set-prompt", "Run the tests.", cwd=fresh, env=env)
        out = self.cli("replay", "sy-1", cwd=fresh, env=dict(env, SAYONCE_CLAUDE=self.fake))
        self.assertEqual(out.returncode, 2)
        self.assertIn("no commit yet", out.stderr)

    def test_cli_end_to_end(self):
        out = self.cli("replay", "sy-1", env=dict(self.env(), SAYONCE_ROOT=self.root))
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("sayonce: replay sy-1 (1 run a side): without the rule, 1 of 1 broke it; with it, 0 of 1 broke it. "
                      "The rule makes the difference.",
                      out.stdout)
        self.assertIn("Last replay:", self.cli("show", "sy-1").stdout)
        self.assert_clean()
