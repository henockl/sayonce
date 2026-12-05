"""Phase 7b: sayonce undo walks back the user's own CLI writes, one call per step."""
import json
import os

from helpers import ProjectCase


class UndoTest(ProjectCase):
    def rule(self, rid, archived=False):
        folder = "archive" if archived else "rules"
        path = os.path.join(self.root, ".claude/sayonce", folder, rid + ".json")
        return json.load(open(path)) if os.path.exists(path) else None

    def undo(self):
        out = self.cli("undo")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        return out.stdout

    def test_create_is_archived_as_undone_and_id_never_reused(self):
        self.remember()
        self.assertIn("Use pnpm", self.read(".claude/rules/sayonce.md"))
        out = self.undo()
        self.assertIn("sayonce: undone sy-1", out)
        self.assertIsNone(self.rule("sy-1"))
        self.assertEqual(self.rule("sy-1", True)["status"], "undone")
        self.assertNotIn("Use pnpm", self.read(".claude/rules/sayonce.md") if self.exists(".claude/rules/sayonce.md") else "")
        self.remember("Deploy from the release branch", "main is unstable")
        self.assertIsNotNone(self.rule("sy-2"))

    def test_supersede_undone_as_one_step(self):
        self.remember()
        self.remember("Use bun for installs, not pnpm", "faster", "--supersedes", "sy-1")
        self.undo()
        self.assertEqual(self.rule("sy-1")["status"], "active")
        self.assertEqual(self.rule("sy-2", True)["status"], "undone")
        render = self.read(".claude/rules/sayonce.md")
        self.assertIn("Use pnpm", render)
        self.assertNotIn("bun", render)

    def test_merge_restores_previous_wording(self):
        self.remember()
        self.remember("Use pnpm, not npm or yarn", "the lockfile is pnpm's", "--merge", "sy-1")
        self.undo()
        self.assertEqual(self.rule("sy-1")["text"], "Use pnpm, not npm")

    def test_end_and_repeat_walks_back(self):
        self.remember()
        self.assertEqual(self.cli("end", "sy-1", "--because", "moved to bun").returncode, 0)
        self.undo()
        self.assertEqual(self.rule("sy-1")["status"], "active")
        self.undo()
        self.assertEqual(self.rule("sy-1", True)["status"], "undone")
        out = self.cli("undo")
        self.assertEqual(out.returncode, 2)
        self.assertIn("nothing to undo", out.stdout + out.stderr)

    def test_hook_writes_are_not_undone(self):
        self.remember()
        from sayonce import store
        from sayonce.redact import Gate
        paths = store.Paths(self.root)
        store.ACTOR = "hook"
        rec = store.get_rule(paths, "sy-1")
        prev = dict(rec)
        rec["status"] = "ended"
        store.save_rule(paths, rec, Gate(self.root), "ended", prev=prev)
        self.undo()  # undoes the CLI create, not the hook's end
        self.assertEqual(self.rule("sy-1", True)["status"], "undone")
