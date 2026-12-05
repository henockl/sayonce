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
