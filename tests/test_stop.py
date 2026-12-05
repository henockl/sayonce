import json

from helpers import ProjectCase, clean_env


class StopTest(ProjectCase):
    def prompt(self, text, sid="s-1"):
        return self.hook("UserPromptSubmit", {"session_id": sid, "prompt": text})[1]

    def stop(self, sid="s-1", active=False):
        return self.hook("Stop", {"session_id": sid, "stop_hook_active": active})[1]

    def test_flagged_unrecorded_blocks_once(self):
        self.prompt("From now on we use pnpm, because the lockfile is pnpm's. Also fix the typo in README.")
        out = self.stop()
        self.assertEqual(out["decision"], "block")
        self.assertIn("say in one line why it isn't a decision", out["reason"])
        self.assertIsNone(self.stop())  # once per turn

    def test_stop_hook_active_and_unflagged(self):
        self.prompt("From now on we use pnpm, because the lockfile is pnpm's.")
        self.assertIsNone(self.stop(active=True))
        self.prompt("Fix the typo in README.")
        self.assertIsNone(self.stop())

    def test_recorded_by_layer_2(self):
        self.prompt("From now on we use pnpm, because the lockfile is pnpm's.")
        out = self.remember()
        self.hook("PostToolUse", {"session_id": "s-1", "tool_name": "Bash",
                                  "tool_input": {"command": "sayonce remember ..."},
                                  "tool_response": {"stdout": out.stdout}})
        self.assertIsNone(self.stop())

    def test_recorded_by_layer_1_only(self):
        self.prompt("From now on we use pnpm, because the lockfile is pnpm's.")
        self.remember(env=clean_env(SAYONCE_SESSION_ID="s-1"))
        self.assertIsNone(self.stop())

    def test_session_rule_counts_as_recorded(self):
        self.prompt("For this session, skip the slow tests.")
        out = self.cli("remember", "--session", "--text", "Skip the slow tests", "--why", "a quick pass",
                       env=clean_env(SAYONCE_SESSION_ID="s-1"))
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIsNone(self.stop())

    def test_new_turn_can_nudge_again(self):
        self.prompt("From now on we use pnpm, because the lockfile is pnpm's.")
        self.assertIsNotNone(self.stop())
        self.prompt("Also: we never squash merges, so history stays readable.")
        self.assertIsNotNone(self.stop())
