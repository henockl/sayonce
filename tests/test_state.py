import os
import subprocess
import time

from helpers import ProjectCase
from sayonce import state, store
from sayonce.redact import Gate


class StateTest(ProjectCase):
    def setUp(self):
        super().setUp()
        self.paths = store.Paths(self.root)
        self.g = Gate(None, {})
        state.ensure(self.paths, self.g)

    def test_local_folder_ignores_itself(self):
        self.assertEqual(self.read(".claude/sayonce/local/.gitignore"), "*\n")
        self.git_init()
        state.touch_session(self.paths, "s-1", self.g)
        out = subprocess.run(["git", "status", "--porcelain", "--untracked-files=all"],
                             cwd=self.root, capture_output=True, text=True)
        self.assertNotIn("local/", out.stdout)

    def test_two_sessions_kept_apart(self):
        state.touch_session(self.paths, "s-1", self.g, source="startup")
        state.touch_session(self.paths, "s-2", self.g, source="resume")
        self.assertEqual(state.load_session(self.paths, "s-1")["source"], "startup")
        self.assertEqual(state.load_session(self.paths, "s-2")["source"], "resume")
        state.touch_session(self.paths, "s-1", self.g, source="clear")
        self.assertEqual(state.load_session(self.paths, "s-2")["source"], "resume")

    def test_unsafe_session_id_is_sanitised(self):
        path = state.session_file(self.paths, "../../etc/passwd")
        self.assertTrue(os.path.realpath(path).startswith(self.paths.sessions))

    def test_prune_drops_only_old_files(self):
        state.touch_session(self.paths, "old", self.g)
        state.touch_session(self.paths, "new", self.g)
        old = state.session_file(self.paths, "old")
        eight_days = time.time() - 8 * 86400
        os.utime(old, (eight_days, eight_days))
        pending = os.path.join(self.paths.pending, "sp-1.json")
        store.write_text(self.paths, pending, "{}", self.g)
        os.utime(pending, (eight_days, eight_days))
        self.assertEqual(state.prune(self.paths), 2)
        self.assertFalse(os.path.exists(old))
        self.assertTrue(os.path.exists(state.session_file(self.paths, "new")))

    def test_error_log_has_no_details(self):
        state.log_error(self.paths, self.g, "PreToolUse", ValueError("secret detail here"))
        log = self.read(".claude/sayonce/local/errors.log")
        self.assertIn("PreToolUse ValueError", log)
        self.assertNotIn("secret detail", log)
