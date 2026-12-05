import json
import os

from helpers import ProjectCase
from sayonce import render, store
from sayonce.redact import Gate


class RenderTest(ProjectCase):
    def setUp(self):
        super().setUp()
        self.paths = store.Paths(self.root)
        self.g = Gate(None, {})

    def add(self, **kw):
        f = {"text": "Use pnpm", "why": "the lockfile is pnpm's"}
        f.update(kw)
        rec = store.add_rule(self.paths, f, self.g, "Dana", None)
        render.render_all(self.paths, self.g)
        return rec

    def test_line_format(self):
        rec = self.add(ends="branch_merged:redesign", ends_text="the redesign is merged",
                       instead="note it in the redesign PR")
        line = render.rule_line(rec)
        self.assertTrue(line.startswith("- Use pnpm. Why: the lockfile is pnpm's. Until: the redesign is merged. "
                                        "Instead: note it in the redesign PR. (Dana, "))
        self.assertTrue(line.endswith(", sy-1)"))

    def test_always_file_and_removal_when_empty(self):
        self.add()
        text = self.read(".claude/rules/sayonce.md")
        self.assertIn(render.MARKER, text)
        self.assertIn("- Use pnpm.", text)
        store.end_rule(self.paths, "sy-1", "moved to bun", self.g, "Dana", None)
        render.render_all(self.paths, self.g)
        self.assertFalse(self.exists(".claude/rules/sayonce.md"))

    def test_path_groups_and_frontmatter(self):
        self.add(text="A", paths=["src/api/**"])
        self.add(text="B", paths=["src/api/**"])
        self.add(text="C", paths=["web/**", "docs/*.md"])
        files = sorted(os.listdir(os.path.join(self.root, ".claude/rules/sayonce")))
        self.assertEqual(files, ["docs-md.md", "src-api.md"])
        api = self.read(".claude/rules/sayonce/src-api.md").splitlines()
        self.assertEqual(api[0], "---")
        self.assertEqual(json.loads(api[1][len("paths: "):]), ["src/api/**"])
        self.assertEqual(api[2], "---")
        self.assertEqual(sum(1 for l in api if l.startswith("- ")), 2)
        self.assertFalse(self.exists(".claude/rules/sayonce.md"))

    def test_command_only_rules_not_rendered(self):
        self.add(commands=["npm *"])
        self.assertFalse(self.exists(".claude/rules/sayonce.md"))
        self.assertFalse(self.exists(".claude/rules/sayonce"))

    def test_stale_group_file_removed(self):
        self.add(text="A", paths=["src/api/**"])
        self.add(text="B", paths=["web/**"])
        store.end_rule(self.paths, "sy-2", "gone", self.g, "Dana", None)
        render.render_all(self.paths, self.g)
        self.assertEqual(os.listdir(os.path.join(self.root, ".claude/rules/sayonce")), ["src-api.md"])

    def test_hand_written_files_never_touched(self):
        self.write(".claude/rules/other.md", "my own rule\n")
        self.write(".claude/rules/sayonce.md", "a person wrote this\n")
        self.add()
        self.assertEqual(self.read(".claude/rules/other.md"), "my own rule\n")
        self.assertEqual(self.read(".claude/rules/sayonce.md"), "a person wrote this\n")

    def test_slug_collision_gets_hash(self):
        self.add(text="A", paths=["a/b"])
        self.add(text="B", paths=["a-b"])
        files = os.listdir(os.path.join(self.root, ".claude/rules/sayonce"))
        self.assertEqual(len(files), 2)
        self.assertIn("a-b.md", files)

    def test_where_rendered(self):
        a = self.add()
        b = self.add(text="B", paths=["src/**"])
        c = self.add(text="C", commands=["npm *"])
        self.assertEqual(render.where_rendered(self.paths, a), ".claude/rules/sayonce.md")
        self.assertEqual(render.where_rendered(self.paths, b), ".claude/rules/sayonce/src.md")
        self.assertIsNone(render.where_rendered(self.paths, c))

    def test_replacement_takes_the_old_lines_place(self):
        self.add(text="First")
        self.add(text="Second")
        self.add(text="Third")
        store.add_rule(self.paths, {"text": "New second", "why": "changed"}, self.g, "Dana", None,
                       supersedes=["sy-2"])
        render.render_all(self.paths, self.g)
        lines = [l for l in self.read(".claude/rules/sayonce.md").splitlines() if l.startswith("- ")]
        self.assertEqual([l.split(".")[0] for l in lines], ["- First", "- New second", "- Third"])

    def test_records_without_order_sort_by_id(self):
        for text in ("A", "B"):
            self.add(text=text)
        for rid in ("sy-1", "sy-2"):
            path = os.path.join(self.paths.rules, rid + ".json")
            rec = json.load(open(path))
            rec.pop("order")
            store.write_text(self.paths, path, json.dumps(rec), self.g)
        render.render_all(self.paths, self.g)
        lines = [l for l in self.read(".claude/rules/sayonce.md").splitlines() if l.startswith("- ")]
        self.assertEqual([l[:3] for l in lines], ["- A", "- B"])
