import json
import os

from helpers import ProjectCase, clean_env, canaries


class SessionRulesTest(ProjectCase):
    def sess(self, *args, sid="s-1"):
        env = clean_env(SAYONCE_SESSION_ID=sid) if sid else clean_env()
        return self.cli(*args, env=env)

    def session_file(self, sid="s-1"):
        return json.loads(self.read(".claude/sayonce/local/sessions/%s.json" % sid))

    def test_with_session_id(self):
        out = self.sess("remember", "--session", "--text", "Skip the slow tests", "--why", "a quick pass")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stdout.splitlines()[0], "sayonce: kept sp-1")
        self.assertEqual(self.session_file()["session_rules"][0]["text"], "Skip the slow tests")
        self.assertFalse(os.listdir(os.path.join(self.root, ".claude/sayonce/rules")))
        self.assertFalse(self.exists(".claude/rules/sayonce.md") and "slow" in self.read(".claude/rules/sayonce.md"))
        journal = ".claude/sayonce/local/journal.jsonl"
        self.assertFalse(self.exists(journal) and "slow" in self.read(journal))
        listed = self.sess("list").stdout
        self.assertIn("sp-1 (this session only) Skip the slow tests", listed)
        self.assertNotIn("sp-1", self.sess("list", sid="s-2").stdout)

    def test_pending_claimed_by_post_tool_use(self):
        out = self.sess("remember", "--session", "--text", "Skip the slow tests", "--why", "a quick pass", sid=None)
        self.assertEqual(out.stdout.splitlines()[0], "sayonce: pending sp-1")
        self.assertTrue(self.exists(".claude/sayonce/local/pending/sp-1.json"))
        self.hook("PostToolUse", {"session_id": "s-9", "tool_name": "Bash", "tool_input": {"command": "x"},
                                  "tool_response": {"stdout": out.stdout}})
        self.assertFalse(self.exists(".claude/sayonce/local/pending/sp-1.json"))
        self.assertEqual(self.session_file("s-9")["session_rules"][0]["id"], "sp-1")

    def test_end_and_refusals(self):
        self.sess("remember", "--session", "--text", "Skip the slow tests", "--why", "a quick pass")
        self.assertEqual(self.sess("end", "sp-1", "--because", "done").returncode, 0)
        self.assertEqual(self.session_file()["session_rules"], [])
        self.assertEqual(self.sess("end", "sp-1", "--because", "again").returncode, 2)
        bad = self.sess("remember", "--session", "--text", "a", "--why", "b", "--path", "src/**")
        self.assertEqual(bad.returncode, 2)
        self.assertIn("--session rules take only", bad.stderr)

    def test_delivered_after_compaction_only(self):
        self.sess("remember", "--session", "--text", "Skip the slow tests", "--why", "a quick pass")
        _, start = self.hook("SessionStart", {"session_id": "s-1", "source": "resume"})
        self.assertNotIn("Skip the slow tests", start["hookSpecificOutput"]["additionalContext"])
        _, compact = self.hook("SessionStart", {"session_id": "s-1", "source": "compact"})
        self.assertIn("For this session only (sp-1): Skip the slow tests.", compact["hookSpecificOutput"]["additionalContext"])
        _, cleared = self.hook("SessionStart", {"session_id": "s-2", "source": "clear"})
        self.assertNotIn("Skip the slow tests", cleared["hookSpecificOutput"]["additionalContext"])
        prompt = self.hook("UserPromptSubmit", {"session_id": "s-1", "prompt": "fix the bug"})[1]
        self.assertIsNone(prompt)

    def test_secret_refused(self):
        name, text, fragment = canaries()[0]
        out = self.sess("remember", "--session", "--text", text, "--why", "it is the key")
        self.assertIn(out.returncode, (0, 4))
        self.assertNotIn(fragment, self.all_kept_text())
