"""Phase 9a: per-person usage counts, and suggesting rules not seen in your last 10 sessions."""
import json
import os
import subprocess
import sys
import unittest

from helpers import BIN, SOLUTION, ProjectCase, canaries, clean_env
from sayonce import UNUSED_AFTER_SESSIONS, cli, hooks, state, store, usage
from sayonce.redact import Gate


def rule(text, **scope):
    rec = {"id": "sy-1", "text": text, "status": "active",
           "scope": scope or {"always": True}}
    return rec


class NamedTest(unittest.TestCase):
    def test_commands_from_wording(self):
        _, cmds = usage.named(rule("Run the tests with make check, not npm test"))
        self.assertIn("make check", cmds)
        self.assertIn("npm test", cmds)
        _, cmds = usage.named(rule("Use pnpm for installs"))
        self.assertEqual(cmds, ["pnpm"])
        _, cmds = usage.named(rule("Never git push to main without review"))
        self.assertEqual(cmds, ["git push"])

    def test_backticks_instead_scope_and_check(self):
        r = rule("Run the e2e tests the right way", commands=["npm run e2e"])
        r["instead"] = "run `MOCK_PAYMENTS=1 npm run e2e`"
        r["check"] = {"kind": "command", "pattern": "yarn e2e"}
        _, cmds = usage.named(r)
        self.assertIn("npm run e2e", cmds)
        self.assertIn("yarn e2e", cmds)

    def test_paths_from_wording_and_scope(self):
        paths, _ = usage.named(rule("Order handlers live in `src/api/v1/orders.js`"))
        self.assertEqual(paths, ["src/api/v1/orders.js"])
        paths, _ = usage.named(rule("Handlers validate input with zod", paths=["src/api/**"]))
        self.assertEqual(paths, ["src/api"])

    def test_names_nothing(self):
        self.assertFalse(usage.names_something(rule("Dates are ISO 8601 in every report")))
        self.assertFalse(usage.names_something(rule("Keep commits small; make each one focused")))
        self.assertFalse(usage.names_something(rule("Prefer git over email for patches")))

    def test_used_by_command_parts(self):
        r = rule("Run the tests with make check, not npm test")
        self.assertTrue(usage.named_used([r], command="cd web && MOCK=1 make check 2>&1 | tail"))
        self.assertTrue(usage.named_used([r], command="npm test -- --watch"))
        self.assertFalse(usage.named_used([r], command="npm install"))
        self.assertFalse(usage.named_used([r], command="make lint"))

    def test_used_by_path(self):
        r = rule("Handlers validate input with zod", paths=["src/api/**"])
        self.assertTrue(usage.named_used([r], rel_path="src/api/v2/users.js"))
        self.assertFalse(usage.named_used([r], rel_path="src/apiary/x.js"))
        self.assertTrue(usage.named_used([r], command="cat src/api/v2/users.js"))

    def test_used_by_prompt_whole_words(self):
        r = rule("Use pnpm for installs")
        self.assertTrue(usage.named_used([r], prompt="Install lodash with pnpm please"))
        self.assertFalse(usage.named_used([r], prompt="pnpmx is something else"))

    def test_ended_rules_never_used(self):
        r = rule("Use pnpm for installs")
        r["status"] = "ended"
        self.assertEqual(usage.named_used([r], command="pnpm install"), [])


class UsageTest(ProjectCase):
    def setUp(self):
        super().setUp()
        self.paths = store.Paths(self.root)
        self.g = Gate(None, {})
        state.ensure(self.paths, self.g)
        self.remember("Handlers in src/api validate input with zod", "bad input crashed orders",
                      "--path", "src/api/**")                                   # sy-1, folder
        self.remember("Run the tests with make check, not npm test", "make starts the test database",
                      "--check-command", "npm test")                            # sy-2, always-on
        self.remember("Dates are ISO 8601 in every report", "a script parses them")  # sy-3, names nothing
        self.remember("Docs are written in British English", "house style",
                      "--path", "docs/**")                                      # sy-4, folder
        self.n = 0

    def rules(self):
        return store.load_rules(self.paths)

    def session(self, *uses):
        """One new session; uses = (rule id, how) pairs."""
        self.n += 1
        sid = "s-%d" % self.n
        usage.count_session(self.paths, self.g, sid, self.rules())
        for rule_id, how in uses:
            usage.note_ids(self.paths, self.g, sid, [rule_id], how)
        return sid

    def data(self):
        return usage.load(self.paths)

    def eligible(self):
        return [r["id"] for r, _, _ in usage.not_seen(self.paths, self.rules())]

    def test_session_counted_once(self):
        rules = self.rules()
        self.assertTrue(usage.count_session(self.paths, self.g, "s-1", rules))
        self.assertFalse(usage.count_session(self.paths, self.g, "s-1", rules))  # resume, compaction
        self.assertTrue(usage.count_session(self.paths, self.g, "s-2", rules))
        self.assertEqual(self.data()["sessions"], 2)

    def test_each_use_once_per_session(self):
        sid = self.session(("sy-4", "delivered"))
        usage.note_ids(self.paths, self.g, sid, ["sy-4"], "delivered")
        usage.note_ids(self.paths, self.g, sid, ["sy-4"], "named")
        self.session(("sy-4", "delivered"))
        entry = self.data()["rules"]["sy-4"]
        self.assertEqual((entry["delivered"], entry["named"], entry["last_seen"]), (2, 1, 2))
        self.assertEqual(state.load_session(self.paths, sid)["uses"]["sy-4"], ["delivered", "named"])

    def test_always_on_delivery_is_not_a_use(self):
        self.session(("sy-2", "delivered"))
        self.assertNotIn("last_seen", self.data()["rules"]["sy-2"])
        self.session(("sy-2", "named"))
        self.assertEqual(self.data()["rules"]["sy-2"]["last_seen"], 2)

    def test_window(self):
        for _ in range(UNUSED_AFTER_SESSIONS):
            self.session(("sy-1", "named"), ("sy-2", "matched"))
        self.assertEqual(self.eligible(), [])          # sy-4 first met in session 1: idle 9
        self.session(("sy-1", "named"), ("sy-2", "matched"))
        self.assertEqual(self.eligible(), ["sy-4"])    # sy-3 names nothing: never

    def test_a_rule_added_later_waits_its_own_ten(self):
        for _ in range(5):
            self.session(("sy-1", "named"), ("sy-2", "named"), ("sy-4", "named"))
        self.remember("Keep the changelog in CHANGELOG.md updated", "release notes come from it")  # sy-5
        for _ in range(10):
            self.session(("sy-1", "named"), ("sy-2", "named"), ("sy-4", "named"))
        self.assertEqual(self.eligible(), [])
        self.session(("sy-1", "named"), ("sy-2", "named"), ("sy-4", "named"))
        self.assertEqual(self.eligible(), ["sy-5"])

    def test_keep(self):
        for _ in range(11):
            self.session(("sy-1", "named"), ("sy-2", "named"))
        self.assertEqual(self.eligible(), ["sy-4"])
        out = self.cli("keep", "sy-4")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("sy-4 stays", out.stdout)
        self.assertEqual(self.eligible(), [])
        for _ in range(10):   # sessions 12-21: none suggests it
            self.session(("sy-1", "named"), ("sy-2", "named"))
            self.assertEqual(self.eligible(), [])
        self.session(("sy-1", "named"), ("sy-2", "named"))
        self.assertEqual(self.eligible(), ["sy-4"])

    def test_keep_refuses_unknown_or_ended(self):
        self.assertEqual(self.cli("keep", "sy-99").returncode, 2)
        self.cli("end", "sy-4", "--because", "done")
        self.assertEqual(self.cli("keep", "sy-4").returncode, 2)
        self.assertTrue(hooks.is_plain_cli_call("sayonce keep sy-1", "/nowhere/sayonce"))

    def test_suggested_once_then_after_another_ten(self):
        for _ in range(11):
            self.session(("sy-1", "named"), ("sy-2", "named"))
        self.assertEqual([r["id"] for r in usage.to_suggest(self.paths, self.g, self.rules())], ["sy-4"])
        self.assertEqual(usage.to_suggest(self.paths, self.g, self.rules()), [])
        for _ in range(10):   # sessions 12-21
            self.session(("sy-1", "named"), ("sy-2", "named"))
            self.assertEqual(usage.to_suggest(self.paths, self.g, self.rules()), [])
        self.session(("sy-1", "named"), ("sy-2", "named"))
        self.assertEqual([r["id"] for r in usage.to_suggest(self.paths, self.g, self.rules())], ["sy-4"])

    def test_entries_dropped_for_rules_no_longer_live(self):
        self.session()
        self.cli("end", "sy-4", "--because", "done")
        self.session()
        self.assertNotIn("sy-4", self.data()["rules"])

    def test_session_only_rules_stay_out_of_the_counts(self):
        sid = self.session()
        usage.note(self.paths, self.g, sid, [{"id": "sp-1"}], "delivered")
        self.assertNotIn("sp-1", self.data()["rules"])
        self.assertEqual(state.load_session(self.paths, sid)["uses"]["sp-1"], ["delivered"])

    def test_review(self):
        for _ in range(11):
            self.session(("sy-1", "delivered"), ("sy-2", "named"))
        report = json.loads(self.cli("review", "--json").stdout)
        self.assertEqual([r["id"] for r in report["not_seen"]], ["sy-4"])
        self.assertEqual(report["not_seen"][0]["idle_sessions"], 10)
        text = self.cli("review").stdout
        self.assertIn("not seen in your last 10 sessions: sy-4 Docs are written in British English", text)
        self.assertIn("never seen in 10 sessions", text)
        self.assertIn("ends it for the whole team", text)

    def test_describe(self):
        entry = {"first": 1, "delivered": 3, "matched": 1, "last_seen": 4}
        self.assertEqual(usage.describe(entry, 17),
                         "delivered in 3 sessions · matched in 1 session · last seen 13 sessions ago")

    def test_notice_wording_and_cap(self):
        recs = [{"id": "sy-%d" % i, "text": "Rule number %d" % i} for i in range(1, 8)]
        line = cli.unused_notice(recs)
        self.assertTrue(line.startswith('Not seen in your last 10 sessions: sy-1 "Rule number 1"'))
        self.assertIn("and 2 more: `sayonce review`", line)
        self.assertNotIn("sy-6", line)
        self.assertIn("ends it for the whole team", line)
        self.assertIn("don't end one without their answer", line)
        self.assertTrue(cli.NOTICE_OTHER < cli.NOTICE_UNUSED < cli.NOTICE_BUDGET)

    def test_usage_file_holds_ids_and_numbers_only(self):
        sid = self.session()
        for _, text, fragment in canaries():
            hooks.run("UserPromptSubmit", stdin=json.dumps({"session_id": sid, "prompt": "pnpm " + text}),
                      stdout=open(os.devnull, "w"), env=clean_env(CLAUDE_PROJECT_DIR=self.root))
        raw = open(os.path.join(self.paths.local, "usage.json")).read()
        data = json.loads(raw)
        for rule_id, entry in data["rules"].items():
            self.assertRegex(rule_id, r"^sy-\d+$")
            self.assertTrue(all(isinstance(v, int) for v in entry.values()), entry)
        for _, _, fragment in canaries():
            self.assertNotIn(fragment, raw)

    def test_two_processes_count_together(self):
        code = ("import sys; sys.path.insert(0, %r)\n"
                "from sayonce import store, usage\nfrom sayonce.redact import Gate\n"
                "p = store.Paths(%r)\n"
                "for i in range(15):\n"
                "    usage.note_ids(p, Gate(None, {}), sys.argv[1] + str(i), ['sy-4'], 'delivered')\n"
                % (SOLUTION, self.root))
        procs = [subprocess.Popen([sys.executable, "-c", code, tag]) for tag in ("a-", "b-")]
        for p in procs:
            self.assertEqual(p.wait(timeout=60), 0)
        self.assertEqual(self.data()["rules"]["sy-4"]["delivered"], 30)


class UsageHooksTest(ProjectCase):
    def setUp(self):
        super().setUp()
        self.remember("Handlers in src/api validate input with zod", "bad input crashed orders",
                      "--path", "src/api/**")                                   # sy-1
        self.remember("Run the tests with make check, not npm test", "make starts the test database",
                      "--check-command", "npm test")                            # sy-2
        self.remember("Docs are written in British English", "house style", "--path", "docs/**")  # sy-3
        self.local = os.path.join(self.root, ".claude", "sayonce", "local")

    def start(self, sid, source="startup"):
        return self.hook("SessionStart", {"session_id": sid, "source": source})[1]

    def data(self):
        with open(os.path.join(self.local, "usage.json")) as f:
            return json.load(f)

    def test_each_hook_records_its_uses(self):
        self.start("s-1")
        self.hook("PreToolUse", {"session_id": "s-1", "tool_name": "Write",
                                 "tool_input": {"file_path": os.path.join(self.root, "src/api/users.js"),
                                                "content": "x"}})
        self.hook("PreToolUse", {"session_id": "s-1", "tool_name": "Bash", "tool_input": {"command": "make check"}})
        self.hook("PreToolUse", {"session_id": "s-1", "tool_name": "Bash", "tool_input": {"command": "npm test"}})
        self.hook("UserPromptSubmit", {"session_id": "s-1", "prompt": "Fix the typo in docs/guide.md"})
        rules = self.data()["rules"]
        self.assertEqual(rules["sy-1"].get("delivered"), 1)   # the pause
        self.assertEqual(rules["sy-1"].get("named"), 1)
        self.assertEqual(rules["sy-2"].get("named"), 1)
        self.assertEqual(rules["sy-2"].get("matched"), 1)
        self.assertEqual(rules["sy-2"].get("breached"), 1)
        self.assertEqual(rules["sy-3"].get("named"), 1)
        uses = state.load_session(store.Paths(self.root), "s-1")["uses"]
        self.assertEqual(sorted(uses["sy-2"]), ["breached", "matched", "named"])

    def test_instructions_loaded_and_keywords_deliver(self):
        self.remember("Migrations are reviewed by two people", "they lock tables", "--keyword", "migration")  # sy-4
        self.start("s-1")
        self.hook("UserPromptSubmit", {"session_id": "s-1", "prompt": "Write a migration for orders"})
        folder = os.path.join(self.root, ".claude", "rules", "sayonce")
        rendered = [os.path.join(folder, n) for n in os.listdir(folder) if n.startswith("docs")]
        self.hook("InstructionsLoaded", {"session_id": "s-1", "file_path": rendered[0],
                                         "load_reason": "path_glob_match"})
        rules = self.data()["rules"]
        self.assertEqual(rules["sy-4"].get("delivered"), 1)
        self.assertEqual(rules["sy-3"].get("delivered"), 1)

    def test_nothing_written_when_nothing_new(self):
        self.start("s-1")
        call = {"session_id": "s-1", "tool_name": "Bash", "tool_input": {"command": "make check"}}
        self.hook("PreToolUse", call)
        files = [os.path.join(self.local, "usage.json"), os.path.join(self.local, "sessions", "s-1.json")]
        before = [os.stat(f).st_mtime_ns for f in files]
        self.hook("PreToolUse", call)
        self.assertEqual([os.stat(f).st_mtime_ns for f in files], before)

    def test_session_start_notice(self):
        for i in range(1, UNUSED_AFTER_SESSIONS + 1):
            out = self.start("s-%d" % i)
            self.assertNotIn("Not seen", out["hookSpecificOutput"]["additionalContext"])
            self.hook("PreToolUse", {"session_id": "s-%d" % i, "tool_name": "Bash",
                                     "tool_input": {"command": "make check && cat src/api/x.js"}})
        self.assertEqual(self.start("s-1", "resume")["systemMessage"].count("not seen"), 0)
        out = self.start("s-11")
        ctx = out["hookSpecificOutput"]["additionalContext"]
        self.assertIn('Not seen in your last 10 sessions: sy-3 "Docs are written in British English"', ctx)
        self.assertIn("`sayonce keep ID`", ctx)
        self.assertIn("not seen lately: sy-3", out["systemMessage"])
        self.assertEqual(self.data()["sessions"], 11)
        again = self.start("s-12")
        self.assertNotIn("Not seen", again["hookSpecificOutput"]["additionalContext"])
        self.assertNotIn("not seen", again["systemMessage"])


if __name__ == "__main__":
    unittest.main()
