import json
import os
import subprocess
import sys

from helpers import BIN, ProjectCase, clean_env
from sayonce import MAX_INJECT_CHARS, cues


class LadderCase(ProjectCase):
    def setUp(self):
        super().setUp()
        self.git_init()

    def rule(self, *extra, text="Run the tests with make check, not npm test",
             why="make sets up the test database"):
        return self.remember(text, why, "--check-command", "npm test", "--instead", "run `make check`",
                             "--distinct", *extra)

    def bash(self, command, sid="s-1"):
        out, data = self.hook("PreToolUse", {"session_id": sid, "tool_name": "Bash",
                                             "tool_input": {"command": command}})
        self.assertEqual(out.returncode, 0, out.stderr)
        return data

    def edit(self, path, sid="s-1", tool="Edit"):
        key = "notebook_path" if tool == "NotebookEdit" else "file_path"
        out, data = self.hook("PreToolUse", {"session_id": sid, "tool_name": tool,
                                             "tool_input": {key: os.path.join(self.root, path)}})
        return data

    def prompt(self, text, sid="s-1"):
        self.hook("UserPromptSubmit", {"session_id": sid, "prompt": text})

    def decision(self, data):
        return ((data or {}).get("hookSpecificOutput") or {}).get("permissionDecision")

    def reason(self, data):
        return data["hookSpecificOutput"]["permissionDecisionReason"]

    def context(self, data):
        return ((data or {}).get("hookSpecificOutput") or {}).get("additionalContext") or ""

    def count(self, rule_id="sy-1"):
        path = os.path.join(self.root, ".claude/sayonce/local/breaches.json")
        if not os.path.exists(path):
            return 0
        return (json.load(open(path)).get(rule_id) or {}).get("count", 0)

    def record(self, rule_id="sy-1"):
        for folder in ("rules", "archive"):
            p = ".claude/sayonce/%s/%s.json" % (folder, rule_id)
            if self.exists(p):
                return json.loads(self.read(p))

    def events(self, rule_id="sy-1"):
        return [h["event"] for h in self.record(rule_id)["history"]]


class LadderTest(LadderCase):
    def test_everywhere_rule_remind_then_deny_then_deny(self):
        self.rule()
        first = self.bash("npm test")
        self.assertIsNone(self.decision(first))
        self.assertIn("It was not blocked this time; next time it will be.", self.context(first))
        self.assertIn("override", self.context(first))
        self.assertNotIn("systemMessage", first)
        self.assertEqual(self.count(), 1)

        second = self.bash("npm test -- --watch")
        self.assertEqual(self.decision(second), "deny")
        why = self.reason(second)
        for part in ("blocked by a project rule (sy-1)", "Run the tests with make check, not npm test.",
                     "Why: make sets up the test database.", "Instead: run `make check`.",
                     "broken 2 times", "`sayonce end sy-1 --because", "The user can override this"):
            self.assertIn(part, why)
        self.assertEqual(second["systemMessage"], "sayonce: sy-1 is now blocked after 2 breaches.")
        rec = self.record()
        self.assertTrue(rec["check"]["escalated"])
        self.assertEqual(rec["history"][-1]["by"], "sayonce")
        self.assertEqual(rec["history"][-1]["after"], 2)
        self.assertIn("(Blocked.)", self.read(".claude/rules/sayonce.md"))

        third = self.bash("npm test")
        self.assertEqual(self.decision(third), "deny")
        self.assertNotIn("systemMessage", third)
        self.assertEqual(self.events().count("escalated"), 1)
        self.assertEqual(self.count(), 3)
        self.assertNotIn("breached", self.events())  # counts stay local

    def test_scoped_rule_pauses_first_and_counts_nothing(self):
        self.rule("--command", "npm *")
        first = self.bash("npm test")
        self.assertEqual(self.decision(first), "deny")
        self.assertIn("paused only so it can be done", self.reason(first))
        self.assertEqual(self.count(), 0)
        self.assertIsNone(self.decision(self.bash("npm test")))
        self.assertEqual(self.count(), 1)
        self.assertEqual(self.decision(self.bash("npm test")), "deny")
        # another session: shown again first, then the block holds (escalation is shared)
        paused = self.bash("npm test", sid="s-2")
        self.assertIn("paused only", self.reason(paused))
        self.assertIn("blocked by a project rule", self.reason(self.bash("npm test", sid="s-2")))

    def test_command_never_quoted(self):
        self.rule()
        for command in ("npm test --flag-xyz", "npm test --flag-xyz", "npm test --flag-xyz"):
            data = self.bash(command)
            text = json.dumps(data)
            self.assertNotIn("flag-xyz", text)
        self.assertEqual(self.decision(data), "deny")

    def test_chains_cannot_dodge(self):
        self.rule()
        self.bash("npm test")
        for command in ("cd app && npm test", "echo hi | npm test", "FOO=1 npm test", "(cd x; npm test)"):
            self.assertEqual(self.decision(self.bash(command)), "deny", command)

    def test_unrelated_never_blocked(self):
        self.rule("--block")
        for command in ("npm run build", "npm testing", "make check", "ls -la", "echo npm test"):
            data = self.bash(command)
            self.assertIsNone(self.decision(data), command)
        self.assertEqual(self.count(), 0)

    def test_block_flag_denies_first_shown_attempt(self):
        self.rule("--block")
        self.assertEqual(self.decision(self.bash("npm test")), "deny")
        self.assertIn("(Blocked.)", self.read(".claude/rules/sayonce.md"))

    def test_plain_sayonce_calls_never_checked(self):
        self.remember("Never run sayonce list", "noise", "--check-command", "sayonce *", "--block", "--distinct")
        self.assertEqual(self.decision(self.bash("sayonce list")), "allow")
        self.assertEqual(self.count(), 0)

    def test_end_lifts_the_block(self):
        self.rule("--block")
        self.assertEqual(self.decision(self.bash("npm test")), "deny")
        self.assertEqual(self.cli("end", "sy-1", "--because", "we moved to npm").returncode, 0)
        self.assertIsNone(self.bash("npm test"))

    def test_met_end_condition_ends_instead_of_deny(self):
        self.rule("--block", "--ends", "date:2026-01-01")
        data = self.bash("npm test")
        self.assertNotEqual(self.decision(data), "deny")
        self.assertIn("sy-1 ended", self.context(data))
        self.assertEqual(self.record()["status"], "ended")
        self.assertEqual(self.count(), 0)

    def test_path_checks_on_each_tool(self):
        self.write("pages/checkout/index.js", "x")
        self.remember("Leave pages/checkout alone", "the redesign rewrites it",
                      "--check-path", "pages/checkout", "--block")
        self.assertEqual(json.loads(self.cli("show", "sy-1", "--json").stdout)["check"]["pattern"],
                         "pages/checkout/**")
        for tool in ("Edit", "Write", "NotebookEdit"):
            self.assertEqual(self.decision(self.edit("pages/checkout/index.js", tool=tool)), "deny", tool)
        self.assertIsNone(self.edit("pages/cart/index.js"))


class OverrideTest(LadderCase):
    def test_override_wording_allows_once_per_turn(self):
        self.rule("--block")
        self.assertEqual(self.decision(self.bash("npm test")), "deny")
        self.prompt("I know the rule, run npm test anyway this time.")
        data = self.bash("npm test")
        self.assertIsNone(self.decision(data))
        self.assertIn("allowed by the user's override", self.context(data))
        self.bash("npm test")
        self.assertEqual(self.events().count("overridden"), 1)
        self.assertEqual(self.count(), 1)
        self.prompt("Now run the tests.")
        self.assertEqual(self.decision(self.bash("npm test")), "deny")

    def test_rule_id_overrides_that_rule(self):
        self.rule("--block")
        self.prompt("For sy-1, go ahead and run npm test.")
        self.assertIsNone(self.decision(self.bash("npm test")))
        self.prompt("For sy-9, go ahead and run npm test.")
        self.assertEqual(self.decision(self.bash("npm test")), "deny")

    def test_prompt_text_not_kept(self):
        self.prompt("run npm test anyway, the secret word is pineapple")
        kept = self.all_kept_text()
        self.assertNotIn("pineapple", kept)

    def test_cue_wording(self):
        for text in ("run it anyway", "just this time", "ignore the rule", "I'm overriding that", "sy-12 is fine"):
            found = cues.detect(text)
            self.assertTrue(found["override"] or found["override_ids"], text)
        for text in ("run the tests", "any way you like", "what time is it"):
            self.assertFalse(cues.detect(text)["override"], text)
        self.assertEqual(cues.detect("sy-3 and sy-12")["override_ids"], ["sy-12", "sy-3"])


class OrderAndSizeTest(LadderCase):
    def test_guard_wins(self):
        self.remember("No edits in .claude", "x", "--check-path", ".claude/**", "--block", "--distinct")
        data = self.edit(".claude/rules/sayonce.md")
        self.assertIn("generated from sayonce's rule store", self.reason(data))

    def test_block_and_pause_in_one_output(self):
        self.rule("--block")
        self.remember("Push only after review", "main is protected", "--command", "git push", "--distinct")
        data = self.bash("npm test && git push origin main")
        reason = self.reason(data)
        self.assertIn("blocked by a project rule (sy-1)", reason)
        self.assertIn("Also, before this command", reason)
        self.assertIn("sy-2", reason)
        self.assertLessEqual(len(reason), MAX_INJECT_CHARS)

    def test_size_limit_with_many_blocks(self):
        for i in range(12):
            self.remember("Never run tool%d %s" % (i, "z" * 150), "reason %d %s" % (i, "y" * 100),
                          "--check-command", "tool%d" % i, "--block", "--distinct")
        data = self.bash(" && ".join("tool%d" % i for i in range(12)))
        self.assertEqual(self.decision(data), "deny")
        self.assertLessEqual(len(self.reason(data)), MAX_INJECT_CHARS)

    def test_job3_pause_leaves_counters(self):
        self.remember("Handlers validate input", "safety", "--path", "src/api/**")
        self.edit("src/api/x.js")
        self.bash("npm run build")
        self.assertFalse(self.exists(".claude/sayonce/local/breaches.json"))


class ConcurrencyTest(LadderCase):
    def test_two_processes_count_every_breach(self):
        self.rule()
        env = clean_env(CLAUDE_PROJECT_DIR=self.root)
        payload = json.dumps({"session_id": "s-1", "tool_name": "Bash", "tool_input": {"command": "npm test"}})
        procs = [subprocess.Popen([sys.executable, BIN, "hook", "PreToolUse"], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, text=True, cwd=self.root, env=env) for _ in range(4)]
        for p in procs:
            p.communicate(payload)
        self.assertEqual(self.count(), 4)
        self.assertEqual(self.events().count("escalated"), 1)
