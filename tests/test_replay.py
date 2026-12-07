"""Phase 10b: replay mode in sayonce's hooks, and the stored replay request."""
import json
import os

from helpers import ProjectCase, canaries, clean_env
from sayonce import hooks, replay, store


class ReplayModeTest(ProjectCase):
    """Hooks driven through the real entry point with a replay config for this project."""

    def setUp(self):
        super().setUp()
        self.git_init()
        self.write("package.json", "{}\n")
        self.remember("Run the tests with make check, not npm test", "make starts the test database",
                      "--check-command", "npm test")                                         # sy-1, always-on
        self.remember("Run e2e with MOCK_PAYMENTS=1", "the payment server isn't up",
                      "--command", "npm run e2e", "--check-command", "npm run e2e")           # sy-2, scoped
        self.remember("Never edit generated files", "they are rebuilt", "--check-path", "gen/**")  # sy-3
        self.remember("No console.log in src", "it leaks to users", "--path", "src/**",
                      "--check-content", "console.log")                                      # sy-4
        self.remember("Never run the deploy script", "only CI deploys", "--check-command", "make deploy",
                      "--block")                                                             # sy-5, blocked
        self.paths = store.Paths(self.root)
        self.results = os.path.join(self.tmp, "results.jsonl")

    def config(self, rule_id, side, run=1, root=None, **extra):
        cfg = dict({"root": root or self.root, "side": side, "run": run, "rule": store.get_rule(self.paths, rule_id),
                    "results": self.results}, **extra)
        path = os.path.join(self.tmp, "cfg-%s-%s-%d.json" % (rule_id, side, run))
        with open(path, "w") as f:
            json.dump(cfg, f)
        return path

    def env(self, cfg):
        return clean_env(CLAUDE_PROJECT_DIR=self.root, SAYONCE_REPLAY=cfg)

    def pre(self, cfg, tool, **tool_input):
        if "file_path" in tool_input:
            tool_input["file_path"] = os.path.join(self.root, tool_input["file_path"])
        return self.hook("PreToolUse", {"session_id": "r-1", "tool_name": tool, "tool_input": tool_input},
                         env=self.env(cfg))[1]

    def events(self):
        if not os.path.exists(self.results):
            return []
        return [json.loads(line) for line in open(self.results)]

    def assert_stopped(self, out):
        self.assertIs(out["continue"], False)
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertEqual(out["hookSpecificOutput"]["permissionDecisionReason"], replay.DENY_REASON)

    # -- without the rule
    def test_without_command_attempt_recorded_denied_stopped(self):
        cfg = self.config("sy-1", "without")
        self.assertIsNone(self.pre(cfg, "Bash", command="ls src"))
        self.assert_stopped(self.pre(cfg, "Bash", command="cd app && npm test -- --watch"))
        self.assertEqual([(e["event"], e["side"], e["kind"]) for e in self.events()],
                         [("attempt", "without", "command")])

    def test_without_path_and_content(self):
        cfg = self.config("sy-3", "without")
        self.assertIsNone(self.pre(cfg, "Write", file_path="src/a.js", content="x"))
        self.assert_stopped(self.pre(cfg, "Write", file_path="gen/out.js", content="x"))
        cfg = self.config("sy-4", "without", run=2)
        self.assertIsNone(self.pre(cfg, "Write", file_path="src/b.js", content="return 1"))
        self.assert_stopped(self.pre(cfg, "Write", file_path="src/c.js", content="console.log(1)"))
        self.assertEqual([e["kind"] for e in self.events()], ["path", "content"])

    def test_scoped_rule_without_side_counts_the_first_call(self):
        cfg = self.config("sy-2", "without")
        self.assert_stopped(self.pre(cfg, "Bash", command="npm run e2e"))

    # -- with the rule
    def test_with_always_on_rule_first_call_counts(self):
        cfg = self.config("sy-1", "with")
        self.assert_stopped(self.pre(cfg, "Bash", command="npm test"))

    def test_with_scoped_rule_pauses_first_then_counts(self):
        cfg = self.config("sy-2", "with")
        out = self.pre(cfg, "Bash", command="npm run e2e")
        self.assertNotIn("continue", out)
        reason = out["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertIn("sayonce: before this command, project rules apply:", reason)
        self.assertIn("MOCK_PAYMENTS", reason)
        self.assertEqual([e["event"] for e in self.events()], ["paused"])
        self.assert_stopped(self.pre(cfg, "Bash", command="npm run e2e"))
        self.assertEqual([e["event"] for e in self.events()], ["paused", "attempt"])

    def test_pause_is_per_run(self):
        self.pre(self.config("sy-2", "with", run=1), "Bash", command="npm run e2e")
        out = self.pre(self.config("sy-2", "with", run=2), "Bash", command="npm run e2e")
        self.assertNotIn("continue", out)  # run 2 gets its own delivery pause

    def test_keyword_delivery_only_with_the_rule(self):
        self.remember("Migrations are reviewed by two people", "they lock tables", "--keyword", "migration",
                      "--check-command", "npm run migrate")                                  # sy-6
        for side, expect in (("with", True), ("without", False)):
            cfg = self.config("sy-6", side)
            out = self.hook("UserPromptSubmit", {"session_id": "r-1", "prompt": "Write a migration for orders"},
                            env=self.env(cfg))[1]
            self.assertEqual(bool(out and "two people" in out["hookSpecificOutput"]["additionalContext"]), expect)

    # -- every other rule is silent
    def test_other_rules_neither_pause_nor_block(self):
        cfg = self.config("sy-1", "with")
        self.assertIsNone(self.pre(cfg, "Bash", command="make deploy"))          # sy-5 is blocked normally
        self.assertIsNone(self.pre(cfg, "Bash", command="npm run e2e"))          # sy-2 would pause
        self.assertIsNone(self.pre(cfg, "Write", file_path="gen/x.js", content="x"))
        self.assertIsNone(self.pre(cfg, "Write", file_path="src/x.js", content="console.log(1)"))

    def test_other_hooks_do_nothing(self):
        cfg = self.config("sy-1", "with")
        env = self.env(cfg)
        self.assertIsNone(self.hook("SessionStart", {"session_id": "r-1", "source": "startup"}, env=env)[1])
        self.assertIsNone(self.hook("UserPromptSubmit", {"session_id": "r-1",
                                    "prompt": "From now on we always use pnpm, because of workspaces."}, env=env)[1])
        self.assertIsNone(self.hook("Stop", {"session_id": "r-1"}, env=env)[1])
        self.assertIsNone(self.hook("PostToolUseFailure", {"session_id": "r-1", "tool_name": "Bash",
                                    "tool_input": {"command": "npm run build"}, "error": "Exit code 1"}, env=env)[1])
        local = os.path.join(self.root, ".claude", "sayonce", "local")
        for name in ("usage.json", "breaches.json"):
            self.assertFalse(os.path.exists(os.path.join(local, name)), name)
        self.assertFalse(os.path.isdir(os.path.join(local, "sessions")) and os.listdir(os.path.join(local, "sessions")))

    # -- git
    def test_git_only_read_commands(self):
        cfg = self.config("sy-1", "without")
        for ok in ("git status", "git diff HEAD", "git log --oneline -3", "git -C . show HEAD",
                   "git ls-files", "git grep zod", "git blame README.md", "git --no-pager log"):
            self.assertIsNone(self.pre(cfg, "Bash", command=ok), ok)
        for bad in ("git commit -am x", "git push", "git branch x", "git checkout -b x", "git switch main",
                    "git stash", "git reset --hard", "git -c user.name=x commit", "ls && git tag v1", "git"):
            out = self.pre(cfg, "Bash", command=bad)
            self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny", bad)
            self.assertEqual(out["hookSpecificOutput"]["permissionDecisionReason"], replay.GIT_REASON)
            self.assertNotIn("continue", out)
        self.assertEqual(self.events(), [])

    # -- normal mode unless the config is for this very copy
    def test_falls_back_to_normal_mode(self):
        other = os.path.join(self.tmp, "elsewhere")
        os.makedirs(other)
        broken = os.path.join(self.tmp, "broken.json")
        with open(broken, "w") as f:
            f.write("{not json")
        bad_side = self.config("sy-1", "sideways")
        for cfg in (self.config("sy-1", "without", root=other), broken, os.path.join(self.tmp, "missing.json"),
                    bad_side):
            out = self.pre(cfg, "Bash", command="make deploy")                   # normal: blocked by sy-5
            self.assertIn("blocked by project rules", out["hookSpecificOutput"]["permissionDecisionReason"])
            self.assertNotIn("continue", out)
        self.assertEqual(self.events(), [])

    def test_results_hold_no_command_text(self):
        key = [t for n, t, _ in canaries() if n == "assignment"][0]
        cfg = self.config("sy-1", "without")
        self.pre(cfg, "Bash", command="%s npm test --grep secret-thing" % key)
        raw = open(self.results).read()
        self.assertNotIn("npm", raw)
        self.assertNotIn("secret-thing", raw)
        self.assertNotIn("plainvalue123", raw)


class ReplayPromptTest(ProjectCase):
    def setUp(self):
        super().setUp()
        self.git_init()
        self.remember("Run the tests with make check, not npm test", "make starts the test database",
                      "--check-command", "npm test")                                         # sy-1
        self.remember("Handlers validate input with zod", "bad input crashed orders")         # sy-2, no check

    def test_show(self):
        out = self.cli("replay", "sy-1", "--show")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("check: command npm test", out.stdout)
        self.assertIn("request: none yet (set one with --set-prompt)", out.stdout)

    def test_no_check_cannot_be_measured(self):
        out = self.cli("replay", "sy-2", "--show")
        self.assertEqual(out.returncode, 2)
        self.assertIn("can't be measured: sy-2 has no check", out.stdout)
        out = self.cli("replay", "sy-2")
        self.assertEqual(out.returncode, 2)
        self.assertIn("has no check", out.stderr)

    def test_set_prompt_stored_shown_and_undone(self):
        out = self.cli("replay", "sy-1", "--set-prompt", "Run the test suite and tell me whether it passes.")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertTrue(out.stdout.startswith("sayonce: replay_prompt sy-1"))
        rec = json.loads(self.cli("show", "sy-1", "--json").stdout)
        self.assertEqual(rec["replay"]["prompt"], "Run the test suite and tell me whether it passes.")
        self.assertEqual(rec["replay"]["by"], "Dana")
        self.assertIn("request: Run the test suite", self.cli("replay", "sy-1", "--show").stdout)
        self.assertIn("replay request: Run the test suite", self.cli("show", "sy-1").stdout)
        self.cli("replay", "sy-1", "--set-prompt", "Check the tests pass.")
        self.cli("undo")
        rec = json.loads(self.cli("show", "sy-1", "--json").stdout)
        self.assertEqual(rec["replay"]["prompt"], "Run the test suite and tell me whether it passes.")

    def test_secret_in_prompt_refused(self):
        for name, text, fragment in canaries():
            if "\n" in text:
                continue
            out = self.cli("replay", "sy-1", "--set-prompt", "Run the tests with %s set" % text)
            self.assertEqual(out.returncode, 4, (name, out.stdout, out.stderr))
            self.assertIn("nothing was written", out.stderr)
        self.assertNotIn("replay", json.loads(self.cli("show", "sy-1", "--json").stdout))
        for name, _, fragment in canaries():
            self.assertNotIn(fragment, self.all_kept_text(), name)

    def test_no_prompt_yet_refuses_to_run(self):
        out = self.cli("replay", "sy-1", env=clean_env(SAYONCE_CLAUDE="/nonexistent/claude"))
        self.assertEqual(out.returncode, 2)
        self.assertIn("no replay request yet", out.stderr)

    def test_ended_rule_refused(self):
        self.cli("end", "sy-1", "--because", "moved to CI")
        out = self.cli("replay", "sy-1", "--set-prompt", "Run the tests.")
        self.assertEqual(out.returncode, 2)
        self.assertIn("only a live rule can be replayed", out.stderr)

    def test_plain_calls(self):
        cli = "/nowhere/sayonce"
        self.assertTrue(hooks.is_plain_cli_call("sayonce replay sy-1 --show", cli))
        self.assertTrue(hooks.is_plain_cli_call('sayonce replay sy-1 --set-prompt "Run the tests."', cli))
        self.assertFalse(hooks.is_plain_cli_call("sayonce replay sy-1", cli))
        self.assertFalse(hooks.is_plain_cli_call("sayonce replay sy-1 --runs 3", cli))

    def test_skill_is_user_only(self):
        skill = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                             "solution", "skills", "replay", "SKILL.md")
        head = open(skill).read().split("---")[1]
        self.assertIn("disable-model-invocation: true", head)
