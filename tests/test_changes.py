"""Phase 9d: `sayonce changes --since REF`, rule changes on a branch for a PR description."""
import json
import os
import shutil
import subprocess

from helpers import ProjectCase, canaries
from sayonce import hooks, store
from sayonce.redact import Gate


class ChangesTest(ProjectCase):
    def setUp(self):
        super().setUp()
        self.git_init()
        self.write("README.md", "shop\n")
        self.write("legacy/import.js", "x\n")
        self.remember("Use npm for installs", "the lockfile is npm's")                              # sy-1
        self.remember("Leave pages/checkout alone until the redesign is merged", "the redesign rewrites it",
                      "--path", "pages/checkout/**")                                                 # sy-2
        self.remember("Every handler in src/api validates its input with zod", "bad input crashed orders",
                      "--path", "src/api/**")                                                        # sy-3
        self.remember("Run the tests with make check, not npm test", "make starts the test database",
                      "--check-command", "npm test")                                                 # sy-4
        self.remember("The legacy importer stays as it is", "it is being replaced", "--anchor", "legacy")  # sy-5
        self.git("checkout", "-q", "-b", "main")
        self.commit("base")
        self.git("checkout", "-q", "-b", "feature")

    def git(self, *args):
        return subprocess.run(["git"] + list(args), cwd=self.root, check=True, capture_output=True, text=True)

    def commit(self, msg):
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", msg)

    def changes(self, *extra):
        out = self.cli("changes", "--since", "main", *extra)
        self.assertEqual(out.returncode, 0, out.stderr)
        return out.stdout

    def groups(self, *extra):
        return json.loads(self.cli("changes", "--since", "main", "--json", *extra).stdout)["groups"]

    def test_nothing_changed(self):
        self.assertEqual(self.changes().strip(), "No project rule changes since main.")
        out = self.cli("changes", "--since", "HEAD")
        self.assertIn("No project rule changes since HEAD.", out.stdout)

    def test_added_replaced_ended_changed_blocked(self):
        self.remember("Use pnpm, not npm", "the monorepo needs workspaces", "--check-command", "npm install",
                      "--supersedes", "sy-1")                                                        # sy-6
        self.cli("end", "sy-2", "--because", "the redesign was merged")
        self.remember("Every handler in src/api validates its input with zod", "bad input crashed orders",
                      "--path", "src/api/v2/**", "--merge", "sy-3")
        self.cli("block", "sy-4", "--check-command", "npm test")
        self.commit("rules")
        text = self.changes()
        self.assertTrue(text.startswith("### Project rules (sayonce) changed since main"))
        self.assertIn("**Added**\n- sy-6 Use pnpm, not npm. Why: the monorepo needs workspaces. (Dana, ", text)
        self.assertIn("applies everywhere; forbids the command `npm install`)", text)
        self.assertIn('**Replaced**\n- sy-1 "Use npm for installs": replaced by sy-6.', text)
        self.assertIn('**Ended**\n- sy-2 "Leave pages/checkout alone until the redesign is merged": ended by Dana: '
                      'the redesign was merged.', text)
        self.assertIn('**Changed**\n- sy-3 "Every handler in src/api validates its input with zod": applies to '
                      '`src/api/v2/**` (was `src/api/**`).', text)
        self.assertIn('**Blocked**\n- sy-4 "Run the tests with make check, not npm test": blocked by Dana.', text)
        order = [text.index(t) for t in ("**Added**", "**Replaced**", "**Ended**", "**Changed**", "**Blocked**")]
        self.assertEqual(order, sorted(order))
        self.assertNotIn("Not included", text)

    def test_added_already_blocked_says_blocked(self):
        self.remember("Run e2e with make e2e, not npm run e2e", "make starts the mock payment server",
                      "--check-command", "npm run e2e", "--distinct")                                # sy-6
        self.cli("block", "sy-6", "--check-command", "npm run e2e")
        self.remember("Use pnpm, not npm", "the monorepo needs workspaces", "--check-command", "npm install",
                      "--supersedes", "sy-1")                                                        # sy-7
        self.commit("rules")
        text = self.changes()
        added = text[text.index("**Added**"):]
        self.assertIn("applies everywhere; blocked: forbids the command `npm run e2e`)", added)
        self.assertIn("applies everywhere; forbids the command `npm install`)", added)
        self.assertNotIn("blocked: forbids the command `npm install`", text)
        self.assertNotIn("**Blocked**", text)  # added already blocked: said on its Added line, not twice

    def test_added_then_ended_or_replaced_and_undone_left_out(self):
        self.remember("Freeze the API until Friday", "release week")                                  # sy-6
        self.cli("end", "sy-6", "--because", "release went out early")
        self.remember("Name branches after tickets", "traceability")                                 # sy-7
        self.remember("Name branches after tickets, lower case", "traceability", "--supersedes", "sy-7")  # sy-8
        self.remember("Try the new formatter", "experiment")                                         # sy-9
        self.cli("undo")
        self.commit("rules")
        g = self.groups()
        self.assertEqual(g["added_then_ended"], ['sy-6 "Freeze the API until Friday": ended by Dana: release went out early.'])
        self.assertEqual(g["added_then_replaced"], ['sy-7 "Name branches after tickets": replaced by sy-8.'])
        self.assertEqual([line.split()[0] for line in g["added"]], ["sy-8"])
        self.assertNotIn("sy-9", json.dumps(g))

    def test_ended_by_a_condition_and_flagged_stale(self):
        self.remember("Leave the old importer alone", "being replaced", "--ends", "path_missing:legacy")  # sy-6
        self.git("checkout", "-q", "main")
        self.commit("sy-6 on main too")       # so it is in the merge-base
        self.git("checkout", "-q", "feature")
        self.git("merge", "-q", "main")
        shutil.rmtree(os.path.join(self.root, "legacy"))
        self.cli("check")
        self.commit("drop legacy")
        g = self.groups()
        self.assertEqual(g["ended"], ['sy-6 "Leave the old importer alone": ended: legacy no longer exists.'])
        self.assertEqual(g["flagged_stale"], ['sy-5 "The legacy importer stays as it is": `legacy` no longer exists.'])

    def test_restored(self):
        self.git("checkout", "-q", "main")
        self.cli("end", "sy-1", "--because", "trying pnpm")
        self.commit("end sy-1 on main")
        self.git("checkout", "-q", "feature")
        self.git("merge", "-q", "main")
        self.cli("undo")
        self.commit("bring npm back")
        self.assertEqual(self.groups()["restored"], ['sy-1 "Use npm for installs": live again (was ended).'])

    def test_project_checks_and_overrides(self):
        self.write("tests/no-npm-test.sh", "exit 0\n")
        self.cli("link", "sy-4", "--project-check", "tests/no-npm-test.sh", "--kind", "test")
        paths = store.Paths(self.root)
        store.record_override(paths, "sy-4", Gate(None, {}), "Dana", "s-1")
        store.record_override(paths, "sy-4", Gate(None, {}), "Sam", "s-2")
        self.commit("link")
        g = self.groups()
        self.assertIn("checked by `tests/no-npm-test.sh`", g["changed"][0])
        self.assertEqual(g["overridden"], ["sy-4: twice, by Dana, Sam."])

    def test_merge_base_not_the_tip(self):
        self.git("checkout", "-q", "main")
        self.remember("Docs are written in British English", "house style")                        # on main only
        self.commit("main moves on")
        self.git("checkout", "-q", "feature")
        self.assertEqual(self.changes().strip(), "No project rule changes since main.")

    def test_uncommitted_changes(self):
        self.remember("Use pnpm, not npm", "workspaces", "--supersedes", "sy-1")
        text = self.changes()
        self.assertIn("No project rule changes since main.", text)
        self.assertIn("Not included: uncommitted rule changes (`sayonce changes --since main --worktree` "
                      "includes them).", text)
        wt = self.changes("--worktree")
        self.assertIn("**Added**\n- sy-6 Use pnpm, not npm.", wt)
        self.assertNotIn("Not included", wt)

    def test_unknown_ref(self):
        out = self.cli("changes", "--since", "nope")
        self.assertEqual(out.returncode, 2)
        self.assertIn("no such ref: nope", out.stderr)

    def test_never_committed_before(self):
        fresh = os.path.join(self.tmp, "fresh")
        os.makedirs(fresh)
        self.git_init(folder=fresh)
        subprocess.run("git checkout -q -b main && git commit -q --allow-empty -m init && git checkout -q -b f",
                       shell=True, cwd=fresh, check=True)
        env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "SAYONCE"))}
        env["SAYONCE_ROOT"] = fresh
        self.cli("remember", "--text", "Use pnpm", "--why", "workspaces", cwd=fresh, env=env)
        subprocess.run("git add -A && git commit -q -m r", shell=True, cwd=fresh, check=True)
        out = self.cli("changes", "--since", "main", cwd=fresh, env=env)
        self.assertIn("**Added**\n- sy-1 Use pnpm.", out.stdout)

    def test_secret_in_an_old_record_is_masked(self):
        key = [t for n, t, _ in canaries() if n == "github"][0]
        fragment = [f for n, _, f in canaries() if n == "github"][0]
        path = os.path.join(self.root, ".claude/sayonce/rules/sy-1.json")
        rec = json.load(open(path))
        rec["why"] = "token %s was in the old lockfile" % key       # planted, bypassing the gate
        with open(path, "w") as f:
            json.dump(rec, f)
        self.commit("planted")
        self.cli("remember", "--text", "Use pnpm, not npm", "--why", "workspaces", "--supersedes", "sy-1")
        self.commit("replace")
        out = self.cli("changes", "--since", "HEAD~2")
        self.assertNotIn(fragment, out.stdout)
        self.assertNotIn(fragment, self.cli("changes", "--since", "HEAD~2", "--json").stdout)

    def test_plain_call(self):
        self.assertTrue(hooks.is_plain_cli_call("sayonce changes --since main", "/nowhere/sayonce"))
        self.assertTrue(hooks.is_plain_cli_call("sayonce changes --since origin/main --worktree --json", "/x/sayonce"))
