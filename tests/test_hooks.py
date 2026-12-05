import os
import subprocess

from helpers import ProjectCase, clean_env
from sayonce import MAX_INJECT_CHARS


class SessionStartTest(ProjectCase):
    def start(self, env_file=None, sid="sess-1", source="startup", root=None):
        root = root or self.root
        extra = {"CLAUDE_PROJECT_DIR": root}
        if env_file:
            extra["CLAUDE_ENV_FILE"] = env_file
        return self.hook("SessionStart", {"session_id": sid, "source": source, "cwd": root},
                         env=clean_env(**extra))

    def test_output_shape_and_size(self):
        self.remember()
        out, data = self.start()
        self.assertEqual(out.returncode, 0)
        self.assertEqual(data["systemMessage"], "sayonce: 1 rule kept")
        ctx = data["hookSpecificOutput"]["additionalContext"]
        self.assertEqual(data["hookSpecificOutput"]["hookEventName"], "SessionStart")
        self.assertLessEqual(len(ctx), MAX_INJECT_CHARS)
        self.assertIn("never by hand", ctx)
        self.assertIn("bin/sayonce", ctx)

    def test_creates_store_and_session_state(self):
        self.start()
        self.assertTrue(self.exists(".claude/sayonce/rules"))
        self.assertEqual(self.read(".claude/sayonce/local/.gitignore"), "*\n")
        self.assertTrue(self.exists(".claude/sayonce/local/sessions/sess-1.json"))

    def test_env_file_exports_session_and_root(self):
        spaced = os.path.join(self.tmp, "my project")
        os.makedirs(spaced)
        env_file = os.path.join(self.tmp, "env.sh")
        self.start(env_file=env_file, root=spaced)
        out = subprocess.run(["bash", "-c", 'source "$1"; printf "%s|%s" "$SAYONCE_SESSION_ID" "$SAYONCE_ROOT"',
                              "_", env_file], capture_output=True, text=True)
        self.assertEqual(out.stdout, "sess-1|%s" % os.path.realpath(spaced))

    def test_no_env_file_when_unset(self):
        out, data = self.start(env_file=None)
        self.assertIsNotNone(data)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "env.sh")))

    def test_rebuilds_renders_from_the_ledger(self):
        self.remember()
        os.unlink(os.path.join(self.root, ".claude/rules/sayonce.md"))
        self.start()
        self.assertIn("Use pnpm", self.read(".claude/rules/sayonce.md"))

    def test_broken_input_exits_quietly(self):
        from helpers import BIN
        import sys
        p = subprocess.run([sys.executable, BIN, "hook", "SessionStart"], input="{not json",
                           env=clean_env(CLAUDE_PROJECT_DIR=self.root), capture_output=True, text=True)
        self.assertEqual((p.returncode, p.stdout), (0, ""))
        p = subprocess.run([sys.executable, BIN, "hook", "NoSuchEvent"], input="{}",
                           env=clean_env(CLAUDE_PROJECT_DIR=self.root), capture_output=True, text=True)
        self.assertEqual((p.returncode, p.stdout), (0, ""))


class GuardTest(ProjectCase):
    PROTECTED = [".claude/sayonce/rules/sy-1.json", ".claude/sayonce/local/sessions/x.json",
                 ".claude/rules/sayonce.md", ".claude/rules/sayonce/src-api.md",
                 ".Claude/Rules/Sayonce.md"]
    ALLOWED = ["src/app.py", "CLAUDE.md", ".claude/rules/other.md", ".claude/settings.json",
               ".claude/rules/sayonce-notes.md"]

    def pre(self, tool, rel, key="file_path"):
        target = os.path.join(self.root, rel)
        return self.hook("PreToolUse", {"tool_name": tool, "tool_input": {key: target}})

    def test_denies_protected_paths_for_each_tool(self):
        for tool, key in (("Edit", "file_path"), ("Write", "file_path"), ("NotebookEdit", "notebook_path")):
            for rel in self.PROTECTED:
                out, data = self.pre(tool, rel, key)
                self.assertEqual(out.returncode, 0)
                self.assertIsNotNone(data, (tool, rel))
                hso = data["hookSpecificOutput"]
                self.assertEqual(hso["permissionDecision"], "deny")
                self.assertIn("sayonce remember", hso["permissionDecisionReason"])

    def test_silent_for_other_paths_and_tools(self):
        for rel in self.ALLOWED:
            out, data = self.pre("Edit", rel)
            self.assertIsNone(data, rel)
        out, data = self.pre("Read", ".claude/rules/sayonce.md")
        self.assertIsNone(data)
        out, data = self.hook("PreToolUse", {"tool_name": "Edit",
                                             "tool_input": {"file_path": os.path.join(self.tmp, "x.md")}})
        self.assertIsNone(data)
