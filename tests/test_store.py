import json
import os
import subprocess
import sys

from helpers import BIN, ProjectCase, clean_env
from sayonce import store
from sayonce.redact import Gate


def fields(**kw):
    base = {"text": "Use pnpm", "why": "the lockfile is pnpm's"}
    base.update(kw)
    return base


class ValidationTest(ProjectCase):
    def setUp(self):
        super().setUp()
        self.g = Gate(None, {})

    def build(self, **kw):
        return store.build_rule(fields(**kw), self.g, "Dana", None)

    def test_required_and_limits(self):
        with self.assertRaises(store.UsageError):
            self.build(why="")
        with self.assertRaises(store.UsageError):
            self.build(text="x" * 201)
        with self.assertRaises(store.UsageError):
            self.build(kind="opinion")
        with self.assertRaises(store.UsageError):
            self.build(always=True, paths=["src/**"])
        with self.assertRaises(store.UsageError):
            self.build(ends_text="when it's done")

    def test_scope_defaults_to_always(self):
        self.assertTrue(self.build()["scope"]["always"])
        rec = self.build(paths=["src/**"])
        self.assertFalse(rec["scope"]["always"])
        self.assertEqual(rec["scope"]["paths"], ["src/**"])

    def test_ends(self):
        self.assertEqual(self.build(ends="branch_merged:redesign")["ends"]["value"], "redesign")
        self.assertIsNone(self.build(ends="manual")["ends"]["value"])
        for bad in ("someday:soon", "date:next week", "path_missing:", "session", "file_contains:x"):
            with self.assertRaises(store.UsageError):
                self.build(ends=bad)

    def test_quote_truncated(self):
        rec = self.build(quote="word " * 100)
        self.assertLessEqual(len(rec["quote"]), 300)

    def test_history_entry(self):
        rec = store.build_rule(fields(), self.g, "Dana", "sess-1")
        self.assertEqual(rec["history"][0]["event"], "created")
        self.assertEqual(rec["history"][0]["by"], "Dana")
        self.assertEqual(rec["history"][0]["session"], "sess-1")
        self.assertNotIn("session", store.build_rule(fields(), self.g, "Dana", None)["history"][0])


class LedgerTest(ProjectCase):
    def setUp(self):
        super().setUp()
        self.paths = store.Paths(self.root)
        self.g = Gate(None, {})

    def test_ids_are_sequential_and_skip_archived(self):
        a = store.add_rule(self.paths, fields(), self.g, "Dana", None)
        b = store.add_rule(self.paths, fields(text="Two"), self.g, "Dana", None)
        self.assertEqual((a["id"], b["id"]), ("sy-1", "sy-2"))
        store.end_rule(self.paths, "sy-2", "no longer true", self.g, "Dana", None)
        c = store.add_rule(self.paths, fields(text="Three"), self.g, "Dana", None)
        self.assertEqual(c["id"], "sy-3")

    def test_ids_unique_under_contention(self):
        procs = [subprocess.Popen([sys.executable, BIN, "remember", "--text", "Rule %d" % i,
                                   "--why", "testing contention"], cwd=self.root,
                                  env=clean_env(SAYONCE_ROOT=self.root),
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                 for i in range(8)]
        for p in procs:
            _, err = p.communicate()
            self.assertEqual(p.returncode, 0, err)
        rules = store.load_rules(self.paths)
        self.assertEqual(sorted(r["id"] for r in rules), sorted("sy-%d" % i for i in range(1, 9)))
        self.assertEqual(sorted(r["text"] for r in rules), sorted("Rule %d" % i for i in range(8)))

    def test_atomic_writes_leave_no_temp_files(self):
        store.add_rule(self.paths, fields(), self.g, "Dana", None)
        leftovers = [n for _, _, files in os.walk(self.paths.store) for n in files if n.startswith(".tmp-")]
        self.assertEqual(leftovers, [])

    def test_end_moves_to_archive(self):
        store.add_rule(self.paths, fields(), self.g, "Dana", None)
        rec = store.end_rule(self.paths, "sy-1", "we moved to bun", self.g, "Lee", "s-9")
        self.assertFalse(self.exists(".claude/sayonce/rules/sy-1.json"))
        self.assertTrue(self.exists(".claude/sayonce/archive/sy-1.json"))
        self.assertEqual(rec["status"], "ended")
        self.assertEqual(rec["history"][-1]["because"], "we moved to bun")
        self.assertEqual(rec["history"][-1]["session"], "s-9")
        with self.assertRaises(store.UsageError):
            store.end_rule(self.paths, "sy-1", "again", self.g, "Lee", None)
        with self.assertRaises(store.UsageError):
            store.end_rule(self.paths, "sy-99", "missing", self.g, "Lee", None)

    def test_refuses_writes_outside_its_files(self):
        for rel in ("CLAUDE.md", ".claude/settings.json", ".claude/rules/other.md", "src/x.py"):
            with self.assertRaises(store.UsageError):
                store.write_text(self.paths, os.path.join(self.root, rel), "x", self.g)

    def test_journal_records_changes(self):
        store.add_rule(self.paths, fields(), self.g, "Dana", None)
        store.end_rule(self.paths, "sy-1", "done", self.g, "Dana", None)
        lines = [json.loads(l) for l in self.read(".claude/sayonce/local/journal.jsonl").splitlines()]
        self.assertEqual([l["op"] for l in lines], ["created", "ended"])
        self.assertIsNone(lines[0]["prev"])
        self.assertEqual(lines[1]["prev"]["status"], "active")


class SessionStampTest(ProjectCase):
    def stamp(self, **env_vars):
        out = self.cli("remember", "--text", "x rule", "--why", "y reason", "--json", "--distinct",
                       env=clean_env(SAYONCE_ROOT=self.root, **env_vars))
        self.assertEqual(out.returncode, 0, out.stderr)
        return json.loads(out.stdout)["rule"]["history"][0].get("session")

    def test_read_order(self):
        self.assertEqual(self.stamp(SAYONCE_SESSION_ID="a-1"), "a-1")
        self.assertEqual(self.stamp(CLAUDE_CODE_SESSION_ID="b-2"), "b-2")
        self.assertEqual(self.stamp(SAYONCE_SESSION_ID="a-1", CLAUDE_CODE_SESSION_ID="b-2"), "a-1")
        self.assertIsNone(self.stamp())


class SupersedeMergeTest(ProjectCase):
    def setUp(self):
        super().setUp()
        self.paths = store.Paths(self.root)
        self.g = Gate(None, {})

    def test_supersede_archives_and_inherits_order(self):
        store.add_rule(self.paths, fields(), self.g, "Dana", None)
        store.add_rule(self.paths, fields(text="Two"), self.g, "Dana", None)
        new = store.add_rule(self.paths, fields(text="Use bun"), self.g, "Lee", "s-2", supersedes=["sy-1"])
        self.assertEqual(new["order"], 1)
        self.assertEqual(new["history"][0]["supersedes"], ["sy-1"])
        old = store.get_rule(self.paths, "sy-1")
        self.assertEqual(old["status"], "superseded")
        self.assertEqual(old["history"][-1]["replaced_by"], "sy-3")
        self.assertEqual(old["history"][-1]["session"], "s-2")
        self.assertTrue(self.exists(".claude/sayonce/archive/sy-1.json"))
        ops = [json.loads(l)["op"] for l in self.read(".claude/sayonce/local/journal.jsonl").splitlines()]
        self.assertEqual(ops[-2:], ["created", "superseded"])

    def test_supersede_needs_active_target(self):
        with self.assertRaises(store.UsageError):
            store.add_rule(self.paths, fields(), self.g, "Dana", None, supersedes=["sy-9"])
        self.assertEqual(store.load_rules(self.paths), [])

    def test_merge_keeps_identity(self):
        store.add_rule(self.paths, fields(quote="we use pnpm", paths=["web/**"], ends="manual"),
                       self.g, "Dana", None)
        rec = store.merge_rule(self.paths, "sy-1", fields(text="Use pnpm everywhere", why="one lockfile",
                                                          quote="pnpm in every package"), self.g, "Lee", "s-2")
        self.assertEqual((rec["id"], rec["who"], rec["quote"]), ("sy-1", "Dana", "we use pnpm"))
        self.assertEqual(rec["scope"]["paths"], ["web/**"])
        self.assertEqual(rec["ends"]["type"], "manual")
        last = rec["history"][-1]
        self.assertEqual((last["event"], last["by"], last["quote"], last["session"]),
                         ("merged", "Lee", "pnpm in every package", "s-2"))
        self.assertEqual(last["prev"]["text"], "Use pnpm")
        self.assertEqual(json.loads(self.read(".claude/sayonce/local/journal.jsonl").splitlines()[-1])["op"], "merged")

    def test_merge_with_scope_flags_replaces_scope(self):
        store.add_rule(self.paths, fields(paths=["web/**"]), self.g, "Dana", None)
        rec = store.merge_rule(self.paths, "sy-1", fields(always=True), self.g, "Lee", None)
        self.assertTrue(rec["scope"]["always"])
        rec = store.merge_rule(self.paths, "sy-1", fields(paths=["src/**"]), self.g, "Lee", None)
        self.assertEqual(rec["scope"]["paths"], ["src/**"])

    def test_merge_requires_why(self):
        store.add_rule(self.paths, fields(), self.g, "Dana", None)
        with self.assertRaises(store.UsageError):
            store.merge_rule(self.paths, "sy-1", fields(why=""), self.g, "Lee", None)

    def test_correct_session_not_journaled(self):
        store.add_rule(self.paths, fields(), self.g, "Dana", "env-id")
        before = self.read(".claude/sayonce/local/journal.jsonl")
        self.assertTrue(store.correct_session(self.paths, "sy-1", "hook-id", self.g))
        self.assertFalse(store.correct_session(self.paths, "sy-1", "hook-id", self.g))
        self.assertEqual(store.get_rule(self.paths, "sy-1")["history"][-1]["session"], "hook-id")
        self.assertEqual(self.read(".claude/sayonce/local/journal.jsonl"), before)


class PathNormaliseTest(ProjectCase):
    def norm(self, *given):
        return store.normalise_paths(self.root, list(given))

    def test_forms(self):
        os.makedirs(os.path.join(self.root, "pages", "checkout"))
        self.write("src/main.py", "x")
        self.assertEqual(self.norm("pages/checkout"), ["pages/checkout/**"])
        self.assertEqual(self.norm("pages/checkout/"), ["pages/checkout/**"])
        self.assertEqual(self.norm("newdir/"), ["newdir/**"])
        self.assertEqual(self.norm("src/main.py"), ["src/main.py"])
        self.assertEqual(self.norm("not/yet"), ["not/yet", "not/yet/**"])
        self.assertEqual(self.norm("./src/*.py"), ["src/*.py"])
        self.assertEqual(self.norm(os.path.join(self.root, "pages", "checkout")), ["pages/checkout/**"])
        self.assertEqual(self.norm(os.path.join(self.root, "src", "main.py")), ["src/main.py"])
        self.assertEqual(self.norm("src/**", "src/**"), ["src/**"])

    def test_refused(self):
        for bad in (os.path.join(self.tmp, "elsewhere"), "../x", "src/../../x", ".", "./", "/"):
            with self.assertRaises(store.UsageError, msg=bad):
                self.norm(bad)

    def test_cli_normalises(self):
        os.makedirs(os.path.join(self.root, "web"))
        out = self.cli("remember", "--text", "x rule", "--why", "y", "--path", "web", "--json")
        self.assertEqual(json.loads(out.stdout)["rule"]["scope"]["paths"], ["web/**"])
        self.assertEqual(self.cli("remember", "--text", "x", "--why", "y", "--path", "../up").returncode, 2)


class AutoEndStaleTest(ProjectCase):
    def setUp(self):
        super().setUp()
        self.paths = store.Paths(self.root)
        self.g = Gate(None, {})
        store.add_rule(self.paths, fields(), self.g, "Dana", None)

    def test_auto_end_idempotent(self):
        rec = store.auto_end(self.paths, "sy-1", "the date has passed", self.g)
        self.assertEqual(rec["history"][-1]["by"], "sayonce")
        self.assertIsNone(store.auto_end(self.paths, "sy-1", "again", self.g))
        self.assertTrue(self.exists(".claude/sayonce/archive/sy-1.json"))

    def test_stale_and_restore(self):
        rec = store.mark_stale(self.paths, "sy-1", ["src/v1"], {"src/v1": {"to": "src/v2", "commit": "abc"}}, self.g)
        self.assertEqual(rec["status"], "stale")
        self.assertIsNone(store.mark_stale(self.paths, "sy-1", ["x"], {}, self.g))
        self.assertTrue(self.exists(".claude/sayonce/rules/sy-1.json"))
        self.assertEqual(store.restore(self.paths, "sy-1", self.g)["status"], "active")
        ops = [json.loads(l)["op"] for l in self.read(".claude/sayonce/local/journal.jsonl").splitlines()]
        self.assertEqual(ops[-2:], ["stale", "restored"])
