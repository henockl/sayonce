"""Phase 9b: linking a rule to a check in the project, and the working-tree snapshot."""
import json
import os
import subprocess

from helpers import ProjectCase, canaries, clean_env
from sayonce import hooks


class LinkTest(ProjectCase):
    def setUp(self):
        super().setUp()
        self.git_init()
        self.remember("Prices are integer cents; never parse them with parseFloat", "floats broke the totals",
                      "--check-content", "parseFloat(")                               # sy-1
        self.remember("Run the tests with make check, not npm test", "make starts the test database",
                      "--check-command", "npm test")                                 # sy-2
        self.remember("Docs are written in British English", "house style", "--path", "docs/**")  # sy-3
        self.write("tests/no-float-prices.test.js", "// scans src for parseFloat(\n")
        self.write("package.json", '{"scripts": {"test": "make check"}}\n')

    def show(self, rule_id):
        return json.loads(self.cli("show", rule_id, "--json").stdout)

    def test_link_records_the_file_and_renders_it(self):
        out = self.cli("link", "sy-1", "--project-check", "tests/no-float-prices.test.js", "--kind", "test")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertTrue(out.stdout.startswith("sayonce: linked sy-1"))
        rec = self.show("sy-1")
        self.assertEqual([(c["path"], c["kind"]) for c in rec["project_checks"]],
                         [("tests/no-float-prices.test.js", "test")])
        self.assertEqual(rec["history"][-1]["event"], "linked")
        self.assertIn("Checked by: `tests/no-float-prices.test.js` (test).", self.read(".claude/rules/sayonce.md"))
        self.assertIn("project check: tests/no-float-prices.test.js (test)", self.cli("show", "sy-1").stdout)

    def test_several_checks_and_relinking_the_same_file(self):
        self.cli("link", "sy-2", "--project-check", "package.json", "--kind", "script")
        self.write(".github/workflows/ci.yml", "jobs: {}\n")
        self.cli("link", "sy-2", "--project-check", "./.github/workflows/ci.yml", "--kind", "hook")
        self.cli("link", "sy-2", "--project-check", "package.json", "--kind", "script")
        self.assertEqual([c["path"] for c in self.show("sy-2")["project_checks"]],
                         [".github/workflows/ci.yml", "package.json"])

    def test_refusals(self):
        for args in (["sy-9", "--project-check", "package.json", "--kind", "script"],     # unknown rule
                     ["sy-1", "--project-check", "tests/nope.js", "--kind", "test"],     # missing file
                     ["sy-1", "--project-check", "../outside.js", "--kind", "test"],     # outside
                     ["sy-1", "--project-check", "package.json", "--kind", "magic"],     # bad kind
                     ["sy-1", "--project-check", "package.json"],                        # no kind
                     ["sy-1", "--remove", "package.json"]):                              # not linked
            self.assertEqual(self.cli("link", *args).returncode, 2, args)
        self.cli("end", "sy-1", "--because", "done")
        self.assertEqual(self.cli("link", "sy-1", "--project-check", "package.json", "--kind", "script").returncode, 2)

    def test_any_active_rule_can_be_linked(self):
        self.write("docs/.vale.ini", "StylesPath = styles\n")
        out = self.cli("link", "sy-3", "--project-check", "docs/.vale.ini", "--kind", "lint")
        self.assertEqual(out.returncode, 0, out.stderr)

    def test_remove(self):
        self.cli("link", "sy-1", "--project-check", "tests/no-float-prices.test.js", "--kind", "test")
        out = self.cli("link", "sy-1", "--remove", "tests/no-float-prices.test.js")
        self.assertTrue(out.stdout.startswith("sayonce: unlinked sy-1"))
        rec = self.show("sy-1")
        self.assertEqual(rec["project_checks"], [])
        self.assertEqual(rec["history"][-1]["event"], "unlinked")
        self.assertTrue(self.exists("tests/no-float-prices.test.js"))   # the user's file is never touched

    def test_undo_reverses_link_and_unlink_not_the_file(self):
        self.cli("link", "sy-1", "--project-check", "tests/no-float-prices.test.js", "--kind", "test")
        self.cli("link", "sy-1", "--remove", "tests/no-float-prices.test.js")
        self.cli("undo")
        self.assertEqual(len(self.show("sy-1")["project_checks"]), 1)
        self.cli("undo")
        self.assertFalse(self.show("sy-1").get("project_checks"))
        self.assertTrue(self.exists("tests/no-float-prices.test.js"))

    def test_plain_calls(self):
        for cmd in ("sayonce link sy-1 --project-check tests/a.js --kind test", "sayonce snapshot",
                    "sayonce snapshot --compare --except tests/a.js"):
            self.assertTrue(hooks.is_plain_cli_call(cmd, "/nowhere/sayonce"), cmd)

    def test_end_names_the_check(self):
        self.cli("link", "sy-2", "--project-check", "package.json", "--kind", "script")
        out = self.cli("end", "sy-2", "--because", "we dropped make")
        self.assertIn("Its project check is in `package.json` (script): propose removing it as a diff", out.stdout)
        self.assertIn("`sayonce link sy-2 --remove PATH`", out.stdout)
        plain = self.cli("end", "sy-3", "--because", "no docs any more")
        self.assertNotIn("project check", plain.stdout)

    def test_automatic_end_names_the_check(self):
        self.write("legacy/old.js", "x\n")
        self.remember("Legacy handlers keep the callback style", "being replaced",
                      "--check-content", "async function", "--ends", "path_missing:legacy")   # sy-4
        self.write("tests/legacy-style.test.js", "// no async in legacy\n")
        self.cli("link", "sy-4", "--project-check", "tests/legacy-style.test.js", "--kind", "test")
        os.remove(os.path.join(self.root, "legacy/old.js"))
        os.rmdir(os.path.join(self.root, "legacy"))
        _, data = self.hook("SessionStart", {"session_id": "s-1", "source": "startup"})
        ctx = data["hookSpecificOutput"]["additionalContext"]
        self.assertIn("Ended: sy-4", ctx)
        self.assertIn("Its project check is in `tests/legacy-style.test.js` (test)", ctx)

    def test_pre_tool_use_ended_line_names_the_check(self):
        self.write("legacy/old.js", "x\n")
        self.remember("Never run the legacy importer", "it corrupts orders",
                      "--check-command", "node legacy/import.js", "--ends", "path_missing:legacy")  # sy-4
        self.cli("link", "sy-4", "--project-check", "package.json", "--kind", "script")
        self.hook("SessionStart", {"session_id": "s-1", "source": "startup"})
        os.remove(os.path.join(self.root, "legacy/old.js"))
        os.rmdir(os.path.join(self.root, "legacy"))
        _, data = self.hook("PreToolUse", {"session_id": "s-1", "tool_name": "Bash",
                                           "tool_input": {"command": "node legacy/import.js"}})
        ctx = data["hookSpecificOutput"]["additionalContext"]
        self.assertIn("sayonce: sy-4 ended", ctx)
        self.assertIn("Its project check is in `package.json` (script)", ctx)

    def test_supersede_asks_about_the_check(self):
        self.cli("link", "sy-2", "--project-check", "package.json", "--kind", "script")
        out = self.remember("Run the tests with just test, not npm test", "we moved to just",
                            "--check-command", "npm test", "--supersedes", "sy-2")
        self.assertIn("sy-2 had a project check in `package.json` (script)", out.stdout)
        self.assertIn("sayonce link sy-4 --project-check package.json --kind script", out.stdout)

    def test_review_candidates_and_missing(self):
        report = json.loads(self.cli("review", "--json").stdout)
        self.assertEqual([r["id"] for r in report["project_check_candidates"]], ["sy-1", "sy-2"])
        self.cli("link", "sy-1", "--project-check", "tests/no-float-prices.test.js", "--kind", "test")
        os.remove(os.path.join(self.root, "tests/no-float-prices.test.js"))
        report = json.loads(self.cli("review", "--json").stdout)
        self.assertEqual([r["id"] for r in report["project_check_candidates"]], ["sy-2"])
        self.assertEqual(report["project_checks_missing"],
                         [{"id": "sy-1", "path": "tests/no-float-prices.test.js", "kind": "test"}])
        text = self.cli("review").stdout
        self.assertIn("project check missing: sy-1 names `tests/no-float-prices.test.js`", text)
        self.assertIn("could be backed by a project check: sy-2", text)

    def test_no_candidates_at_session_start(self):
        _, data = self.hook("SessionStart", {"session_id": "s-1", "source": "startup"})
        self.assertNotIn("project check", json.dumps(data))

    def test_a_secret_in_the_path_is_refused_never_kept(self):
        for name, text, fragment in canaries():
            if name not in ("assignment", "entropy"):
                continue
            self.write("tests/%s.js" % text, "x\n")
            out = self.cli("link", "sy-1", "--project-check", "tests/%s.js" % text, "--kind", "test")
            self.assertEqual(out.returncode, 4)
            self.assertIn("use a glob for it instead: --project-check tests/*", out.stderr)
            self.assertNotIn(fragment, out.stderr + out.stdout)
            self.assertNotIn(fragment, self.all_kept_text())


class SnapshotTest(ProjectCase):
    def setUp(self):
        super().setUp()
        self.git_init()
        self.write("src/cart/total.js", "export const total = 1;\n")
        self.write("src/api/orders.js", "export const orders = [];\n")
        self.write("package.json", '{"scripts": {"test": "node tests/run.js"}}\n')
        subprocess.run("git add -A && git commit -qm init", shell=True, cwd=self.root, check=True)

    def compare(self, *excepts):
        args = ["snapshot", "--compare", "--json"]
        for e in excepts:
            args += ["--except", e]
        out = self.cli(*args)
        return out.returncode, json.loads(out.stdout)

    def test_unchanged_tree_compares_equal(self):
        self.assertEqual(self.cli("snapshot").returncode, 0)
        code, res = self.compare()
        self.assertEqual((code, res["same"]), (0, True))

    def test_a_planted_file_deleted_again_compares_equal(self):
        self.cli("snapshot")
        self.write("src/cart/sayonce-probe.js", "parseFloat(price)\n")
        code, res = self.compare()
        self.assertEqual(code, 5)
        self.assertEqual(res["differences"], [["src/cart/sayonce-probe.js", "added since the snapshot"]])
        os.remove(os.path.join(self.root, "src/cart/sayonce-probe.js"))
        self.assertEqual(self.compare()[0], 0)

    def test_changes_are_named(self):
        self.cli("snapshot")
        self.write("src/api/orders.js", "changed\n")
        os.remove(os.path.join(self.root, "src/cart/total.js"))
        _, res = self.compare()
        self.assertEqual(dict(res["differences"]), {"src/api/orders.js": "changed since the snapshot",
                                                    "src/cart/total.js": "deleted since the snapshot"})

    def test_except_leaves_the_checks_files_out(self):
        self.cli("snapshot")
        self.write("tests/no-float.test.js", "check\n")
        self.write("package.json", '{"scripts": {"test": "node tests/run.js && node tests/no-float.test.js"}}\n')
        code, res = self.compare("tests/no-float.test.js", "package.json")
        self.assertEqual((code, res["same"], res["excepted_with_earlier_changes"]), (0, True, []))
        self.assertEqual(self.compare("tests", "package.json")[0], 0)   # a folder works too

    def test_staged_only_change_is_seen(self):
        self.write("src/api/orders.js", "staged\n")
        subprocess.run(["git", "add", "src/api/orders.js"], cwd=self.root, check=True)
        self.cli("snapshot")
        subprocess.run(["git", "reset", "-q", "src/api/orders.js"], cwd=self.root, check=True)
        _, res = self.compare()
        self.assertEqual(res["differences"], [["src/api/orders.js", "content differs from the snapshot"]])

    def test_head_moving_is_reported(self):
        self.cli("snapshot")
        subprocess.run("git commit -q --allow-empty -m more", shell=True, cwd=self.root, check=True)
        code, res = self.compare()
        self.assertEqual(code, 5)
        self.assertTrue(res["head"].startswith("HEAD moved"))

    def test_target_file_with_uncommitted_changes(self):
        """The user's change: a file already has uncommitted work when the check is written."""
        mine = "export const total = 1;\n// the user's own work in progress\n"
        self.write("src/cart/total.js", mine)
        self.cli("snapshot")
        # Restored correctly (the violation line removed, the user's work kept): equal.
        self.write("src/cart/total.js", mine + "parseFloat(price)\n")
        self.assertEqual(self.compare()[0], 5)
        self.write("src/cart/total.js", mine)
        self.assertEqual(self.compare()[0], 0)
        # Restored with git checkout: the user's work is gone, and that is reported.
        self.write("src/cart/total.js", mine + "parseFloat(price)\n")
        subprocess.run(["git", "checkout", "-q", "--", "src/cart/total.js"], cwd=self.root, check=True)
        code, res = self.compare()
        self.assertEqual(code, 5)
        self.assertEqual(res["differences"],
                         [["src/cart/total.js", "back to the committed version (its uncommitted changes are gone)"]])

    def test_a_check_file_that_was_already_dirty_is_named(self):
        self.write("package.json", '{"scripts": {"test": "node tests/run.js", "lint": "eslint ."}}\n')
        self.cli("snapshot")
        self.write("package.json", '{"scripts": {"test": "make check", "lint": "eslint ."}}\n')
        out = self.cli("snapshot", "--compare", "--except", "package.json")
        self.assertEqual(out.returncode, 0)
        self.assertIn("note: package.json had uncommitted changes before the snapshot", out.stdout)

    def test_env_files_are_never_read(self):
        with open(os.path.join(self.root, ".gitignore"), "w") as f:
            f.write("")
        self.write(".env", "API_KEY=" + "plainvalue123\n")
        self.cli("snapshot")
        raw = open(os.path.join(self.root, ".claude/sayonce/local/snapshot.json")).read()
        self.assertRegex(json.loads(raw)["files"][".env"], r"^-\|env:\d+:\d+$")
        self.assertNotIn("plainvalue123", raw)

    def test_sayonce_own_files_are_left_out(self):
        self.cli("snapshot")
        self.remember("Docs are written in British English", "house style", "--path", "docs/**")
        self.assertEqual(self.compare()[0], 0)

    def test_a_secret_file_name_is_kept_masked(self):
        key = "Q7v9Lm2Kp4" + "Rt8Zx1Wb6N" + "c3Hd5Fg0Js2A"
        self.write("notes/%s.txt" % key, "x\n")
        self.assertEqual(self.cli("snapshot").returncode, 0)
        raw = open(os.path.join(self.root, ".claude/sayonce/local/snapshot.json")).read()
        self.assertNotIn(key, raw)
        self.assertEqual(self.compare()[0], 0)

    def test_needs_a_snapshot_and_git(self):
        self.assertEqual(self.cli("snapshot", "--compare").returncode, 2)
        self.assertEqual(self.cli("snapshot", "--except", "x").returncode, 2)
        bare = os.path.join(self.tmp, "nogit")
        os.makedirs(bare)
        out = self.cli("snapshot", cwd=bare, env=clean_env(SAYONCE_ROOT=bare))
        self.assertEqual(out.returncode, 2)
