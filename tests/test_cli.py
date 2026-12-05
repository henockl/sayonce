import json
import re

from helpers import ProjectCase, canaries

MARKER_RE = re.compile(r"sayonce: (\w+) (s[yp]-\d+)")  # the hook's regex (approach 7.3)


class CliTest(ProjectCase):
    def test_remember_plain_marker_is_first_line(self):
        out = self.remember()
        lines = out.stdout.splitlines()
        self.assertEqual(lines[0], "sayonce: recorded sy-1")
        self.assertIn("in: .claude/rules/sayonce.md", out.stdout)

    def test_remember_json_is_valid_with_marker_field(self):
        out = self.cli("remember", "--text", "Use pnpm", "--why", "lockfile", "--path", "web/**", "--json")
        self.assertEqual(out.returncode, 0, out.stderr)
        data = json.loads(out.stdout)
        self.assertEqual(data["marker"], "sayonce: recorded sy-1")
        self.assertEqual(data["rendered"], ".claude/rules/sayonce/web.md")
        self.assertEqual(MARKER_RE.search(out.stdout).groups(), ("recorded", "sy-1"))

    def test_end_marker_in_both_modes(self):
        self.remember()
        self.remember(text="Second rule")
        out = self.cli("end", "sy-1", "--because", "moved to bun")
        self.assertEqual(out.stdout.splitlines()[0], "sayonce: ended sy-1")
        out = self.cli("end", "sy-2", "--because", "done", "--json")
        self.assertEqual(json.loads(out.stdout)["marker"], "sayonce: ended sy-2")

    def test_list_and_show(self):
        out = self.cli("list")
        self.assertEqual(out.stdout.strip(), "sayonce: no rules kept")
        self.remember("Use pnpm, not npm", "the lockfile is pnpm's", "--quote", "we use pnpm here")
        self.assertIn("sy-1 (everywhere) Use pnpm, not npm", self.cli("list").stdout)
        self.assertEqual(len(json.loads(self.cli("list", "--json").stdout)["rules"]), 1)
        shown = self.cli("show", "sy-1").stdout
        self.assertIn('said: "we use pnpm here"', shown)
        self.assertEqual(json.loads(self.cli("show", "sy-1", "--json").stdout)["id"], "sy-1")
        self.assertNotIn("sayonce:", self.cli("list").stdout.splitlines()[0])  # reads carry no marker

    def test_list_all_includes_archived(self):
        self.remember()
        self.cli("end", "sy-1", "--because", "done")
        self.assertEqual(self.cli("list").stdout.strip(), "sayonce: no rules kept")
        self.assertIn("sy-1 [ended]", self.cli("list", "--all").stdout)

    def test_usage_errors_exit_2(self):
        self.assertEqual(self.cli("show", "sy-9").returncode, 2)
        self.assertEqual(self.cli("end", "sy-9", "--because", "x").returncode, 2)
        self.assertEqual(self.cli("remember", "--text", "no reason").returncode, 2)
        self.assertEqual(self.cli("remember", "--text", "x", "--why", "y", "--ends", "never:x").returncode, 2)
        self.assertEqual(self.cli().returncode, 2)

    def test_secret_refused_exit_4_and_nothing_written(self):
        token = canaries()[0][1]
        out = self.cli("remember", "--text", token, "--why", "deploys")
        self.assertEqual(out.returncode, 4)
        self.assertIn("refused", out.stderr)
        self.assertNotIn(token, out.stdout + out.stderr)
        self.assertFalse(self.exists(".claude/sayonce/rules/sy-1.json"))

    def test_masked_value_is_reported(self):
        token = canaries()[0][1]
        out = self.remember(text="Use the staging key %s only for the nightly import job" % token)
        self.assertIn("note: a value that looked like a secret", out.stdout)
        self.assertNotIn(token, out.stdout)


class OverlapCliTest(ProjectCase):
    def test_overlap_exits_3_and_writes_nothing(self):
        self.remember("Use pnpm, not npm", "the lockfile is pnpm's")
        out = self.cli("remember", "--text", "Use bun instead of pnpm", "--why", "faster installs")
        self.assertEqual(out.returncode, 3)
        self.assertIsNone(MARKER_RE.search(out.stdout))
        self.assertIn("sy-1 (everywhere) Use pnpm, not npm.", out.stdout)
        self.assertIn("--supersedes sy-1", out.stdout)
        self.assertFalse(self.exists(".claude/sayonce/rules/sy-2.json"))
        out = self.cli("remember", "--text", "Use bun instead of pnpm", "--why", "faster", "--json")
        self.assertEqual(out.returncode, 3)
        data = json.loads(out.stdout)
        self.assertNotIn("marker", data)
        self.assertEqual(data["overlap"][0]["id"], "sy-1")

    def test_supersedes(self):
        self.remember("Use pnpm, not npm", "the lockfile is pnpm's")
        self.remember("Never commit directly to main", "main is protected")
        out = self.remember("Use bun instead of pnpm", "faster installs", "--supersedes", "sy-1")
        self.assertEqual(out.stdout.splitlines()[0], "sayonce: recorded sy-3")
        self.assertIn("replaces: sy-1", out.stdout)
        lines = [l for l in self.read(".claude/rules/sayonce.md").splitlines() if l.startswith("- ")]
        self.assertTrue(lines[0].startswith("- Use bun instead of pnpm."))
        self.assertNotIn("Use pnpm, not npm", self.read(".claude/rules/sayonce.md"))
        self.assertEqual(json.loads(self.cli("show", "sy-1", "--json").stdout)["status"], "superseded")
        self.assertIn("(replaced by sy-3)", self.cli("show", "sy-1").stdout)

    def test_merge(self):
        self.remember("Use pnpm, not npm", "the lockfile is pnpm's", "--path", "web/**",
                      "--quote", "we use pnpm")
        out = self.cli("remember", "--text", "Use pnpm, not npm, in every package", "--why", "one lockfile",
                       "--merge", "sy-1", "--quote", "pnpm everywhere in web", "--json")
        self.assertEqual(out.returncode, 0, out.stderr)
        data = json.loads(out.stdout)
        self.assertEqual(data["marker"], "sayonce: merged sy-1")
        self.assertEqual(data["rule"]["scope"]["paths"], ["web/**"])
        self.assertEqual(data["rule"]["quote"], "we use pnpm")
        self.assertEqual(data["rule"]["history"][-1]["quote"], "pnpm everywhere in web")
        self.assertIn("(was: Use pnpm, not npm)", self.cli("show", "sy-1").stdout)
        self.assertEqual(self.cli("remember", "--text", "x", "--merge", "sy-1").returncode, 2)

    def test_distinct(self):
        self.remember("Use pnpm, not npm", "the lockfile is pnpm's")
        out = self.remember("Use npm in legacy/, not pnpm", "legacy has no pnpm lockfile", "--distinct")
        rec = json.loads(self.cli("show", "sy-2", "--json").stdout)
        self.assertEqual(rec["history"][0]["distinct_from"], ["sy-1"])

    def test_supersede_still_checks_other_rules(self):
        self.remember("Use pnpm, not npm", "lockfile")
        self.remember("Use pnpm workspaces", "monorepo", "--distinct")
        out = self.cli("remember", "--text", "Use bun, not pnpm", "--why", "faster", "--supersedes", "sy-1")
        self.assertEqual(out.returncode, 3)
        self.assertIn("sy-2", out.stdout)
        self.assertNotIn("  sy-1", out.stdout)
        self.remember("Use bun, not pnpm", "faster", "--supersedes", "sy-1", "--distinct")

    def test_bad_combinations_exit_2(self):
        self.remember("Use pnpm, not npm", "lockfile")
        self.assertEqual(self.cli("remember", "--text", "a", "--why", "b", "--supersedes", "sy-1",
                                  "--merge", "sy-1").returncode, 2)
        self.assertEqual(self.cli("remember", "--text", "a", "--why", "b", "--supersedes", "sy-9").returncode, 2)
        self.cli("end", "sy-1", "--because", "done")
        self.assertEqual(self.cli("remember", "--text", "a", "--why", "b", "--merge", "sy-1").returncode, 2)

    def test_separate_scopes_not_compared(self):
        self.remember("Use pnpm, not npm", "lockfile", "--path", "web/**")
        out = self.cli("remember", "--text", "Use pnpm, not npm", "--why", "lockfile", "--path", "api/**")
        self.assertEqual(out.returncode, 0, out.stdout)


class CheckAndEndsCliTest(ProjectCase):
    def test_check_reports_and_marks(self):
        import os
        import subprocess
        self.git_init()
        os.makedirs(os.path.join(self.root, "legacy"))
        self.remember("Don't edit legacy", "it is being deleted", "--ends", "path_missing:legacy")
        self.assertEqual(self.cli("check").stdout.strip(), "nothing changed")
        os.rmdir(os.path.join(self.root, "legacy"))
        out = self.cli("check")
        self.assertEqual(out.stdout.splitlines()[0], "sayonce: ended sy-1")
        self.assertIn("legacy no longer exists", out.stdout)
        data = json.loads(self.cli("check", "--json").stdout)
        self.assertEqual(data["markers"], [])

    def test_end_validation(self):
        self.assertEqual(self.cli("remember", "--text", "a", "--why", "b", "--ends", "branch_merged:x").returncode, 2)
        self.assertEqual(self.cli("remember", "--text", "a", "--why", "b", "--ends", "session").returncode, 2)
        self.assertEqual(self.cli("remember", "--text", "a", "--why", "b", "--ends", "file_lacks:x").returncode, 2)
        self.assertEqual(self.cli("remember", "--text", "a", "--why", "b", "--ends", "path_missing:../x").returncode, 2)
        out = self.cli("remember", "--text", "a", "--why", "b", "--ends", "path_missing:./old/", "--json")
        self.assertEqual(json.loads(out.stdout)["rule"]["ends"]["value"], "old")

    def test_anchor_validation_and_base(self):
        import subprocess
        self.git_init()
        self.write("src/a.js", "x")
        subprocess.run(["git", "add", "-A"], cwd=self.root)
        subprocess.run(["git", "commit", "-q", "-m", "i"], cwd=self.root)
        self.assertEqual(self.cli("remember", "--text", "a", "--why", "b", "--anchor", "nope").returncode, 2)
        out = self.cli("remember", "--text", "a", "--why", "b", "--anchor", "src/a.js", "--path", "src/**/*.js",
                       "--ends", "branch_merged:x", "--json")
        rule = json.loads(out.stdout)["rule"]
        self.assertEqual(rule["anchors"], ["src/a.js", "src"])
        self.assertEqual(len(rule["ends"]["base"]), 40)

    def test_check_is_allowed_as_a_plain_call(self):
        out, data = self.hook("PreToolUse", {"tool_name": "Bash", "tool_input": {"command": "sayonce check"}})
        self.assertEqual(data["hookSpecificOutput"]["permissionDecision"], "allow")


class CheckFlagsCliTest(ProjectCase):
    def test_flags_and_show(self):
        out = self.cli("remember", "--text", "No npm test", "--why", "make", "--check-command", "Bash(npm  test)", "--json")
        self.assertEqual(json.loads(out.stdout)["rule"]["check"],
                         {"kind": "command", "pattern": "npm test", "escalated": False})
        shown = self.cli("show", "sy-1").stdout
        self.assertIn("check: command npm test; not blocked yet; broken 0 times here", shown)
        self.assertEqual(self.cli("remember", "--text", "a", "--why", "b", "--block").returncode, 2)
        self.assertEqual(self.cli("remember", "--text", "a", "--why", "b", "--check-command", "x",
                                  "--check-path", "y").returncode, 2)

    def test_block_command(self):
        self.remember("No npm test", "make")
        self.assertEqual(self.cli("block", "sy-1").returncode, 2)  # no check yet
        out = self.cli("block", "sy-1", "--check-command", "npm test")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stdout.splitlines()[0], "sayonce: blocked sy-1")
        rec = json.loads(self.cli("show", "sy-1", "--json").stdout)
        self.assertTrue(rec["check"]["escalated"])
        self.assertEqual(rec["history"][-1]["event"], "escalated")
        self.assertIn("(Blocked.)", self.read(".claude/rules/sayonce.md"))
        self.cli("end", "sy-1", "--because", "done")
        self.assertEqual(self.cli("block", "sy-1").returncode, 2)  # ended rules refuse

    def test_merge_keeps_check(self):
        self.remember("No npm test", "make", "--check-command", "npm test", "--block")
        self.remember("Never run npm test", "make sets up the db", "--merge", "sy-1")
        self.assertEqual(json.loads(self.cli("show", "sy-1", "--json").stdout)["check"]["pattern"], "npm test")

    def test_block_is_a_plain_call(self):
        out, data = self.hook("PreToolUse", {"tool_name": "Bash", "tool_input": {"command": "sayonce block sy-1"}})
        self.assertEqual(data["hookSpecificOutput"]["permissionDecision"], "allow")


class GluedStarTest(ProjectCase):
    def test_glued_star_refused_with_hint(self):
        for flag in ("--check-command", "--command"):
            out = self.cli("remember", "--text", "a", "--why", "b", flag, "npm test*")
            self.assertEqual(out.returncode, 2, flag)
            self.assertIn("Use the plain form 'npm test'", out.stderr)
            self.assertIn("'npm test *'", out.stderr)
        self.assertEqual(self.cli("block", "sy-9", "--check-command", "git push*").returncode, 2)
        for ok in ("npm test", "npm *", "rm src/*", "npm test *"):
            out = self.cli("remember", "--text", "Rule %s" % ok, "--why", "b", "--check-command", ok, "--distinct")
            self.assertEqual(out.returncode, 0, (ok, out.stderr))
