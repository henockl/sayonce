"""Phase 7b: sayonce review, plain and JSON."""
import json
import subprocess

from helpers import ProjectCase


class ReviewTest(ProjectCase):
    def test_empty_project(self):
        out = self.cli("review")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("nothing to review", out.stdout)

    def test_sections(self):
        self.git_init()
        self.write("src/a.js", "x\n")
        self.write("CLAUDE.md", "- Entry point is `src/a.js`.\n")
        subprocess.run(["git", "add", "-A"], cwd=self.root, check=True)
        subprocess.run(["git", "commit", "-qm", "i"], cwd=self.root, check=True)
        subprocess.run(["git", "mv", "src/a.js", "src/b.js"], cwd=self.root, check=True)
        subprocess.run(["git", "commit", "-qm", "mv"], cwd=self.root, check=True)
        self.remember("Run the tests with make check, not npm test", "make sets up the db",
                      "--check-command", "npm test", "--instead", "run make check")
        self.remember("Hold releases until the audit", "legal asked", "--ends", "manual:the audit is done")
        self.write(".claude/sayonce/local/breaches.json", '{"sy-1": {"count": 1, "last": "x"}}')
        data = json.loads(self.cli("review", "--json").stdout)
        self.assertEqual(data["stale_paths_in_your_files"][0]["to"], "src/b.js")
        self.assertEqual([r["id"] for r in data["near_block"]], ["sy-1"])
        self.assertEqual([r["id"] for r in data["waiting_for_a_person"]], ["sy-2"])
        plain = self.cli("review").stdout
        self.assertIn("renamed to `src/b.js`", plain)
        self.assertIn("one breach from a block: sy-1", plain)
        self.assertIn("waiting for a person: sy-2", plain)
