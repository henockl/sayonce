import datetime
import os
import subprocess

from helpers import ProjectCase
from sayonce import conditions


def rule(kind, value=None, base=None, anchors=None, status="active"):
    ends = {"type": kind, "value": value, "text": "test"} if kind else None
    if base:
        ends["base"] = base
    return {"id": "sy-1", "text": "x", "why": "y", "ends": ends, "anchors": anchors or [], "status": status}


class GitCase(ProjectCase):
    def setUp(self):
        super().setUp()
        self.git_init()
        self.g("checkout", "-q", "-b", "main")
        self.commit("init")

    def g(self, *args, cwd=None):
        out = subprocess.run(["git"] + list(args), cwd=cwd or self.root, capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        return out.stdout.strip()

    def commit(self, message, name=None):
        name = name or message.replace(" ", "-")
        self.write("files/%s.txt" % name, message)
        self.g("add", "-A")
        self.g("commit", "-q", "-m", message)
        return self.g("rev-parse", "HEAD")

    def outcome(self, rec):
        return conditions.evaluate(self.root, rec)["outcome"]


class BranchMergedTest(GitCase):
    def test_merge_commit(self):
        base = conditions.default_base(self.root)
        self.g("checkout", "-q", "-b", "redesign")
        self.commit("redesign work")
        self.g("checkout", "-q", "main")
        self.commit("main moves on")
        rec = rule("branch_merged", "redesign", base)
        self.assertEqual(self.outcome(rec), "not_met")
        self.g("merge", "-q", "--no-edit", "--no-ff", "redesign")
        verdict = conditions.evaluate(self.root, rec)
        self.assertEqual(verdict["outcome"], "met")
        self.assertIn("redesign was merged into main", verdict["reason"])

    def test_fast_forward(self):
        base = conditions.default_base(self.root)
        self.g("checkout", "-q", "-b", "redesign")
        self.commit("redesign work")
        self.g("checkout", "-q", "main")
        self.g("merge", "-q", "--ff-only", "redesign")
        self.assertEqual(self.outcome(rule("branch_merged", "redesign", base)), "met")

    def test_branch_without_commits_is_not_merged(self):
        base = conditions.default_base(self.root)
        self.g("branch", "redesign")
        self.assertEqual(self.outcome(rule("branch_merged", "redesign", base)), "not_met")
        self.commit("main moves on")
        self.assertEqual(self.outcome(rule("branch_merged", "redesign", base)), "not_met")

    def test_deleted_after_merge_commit(self):
        base = conditions.default_base(self.root)
        self.g("checkout", "-q", "-b", "redesign")
        self.commit("redesign work")
        self.g("checkout", "-q", "main")
        self.g("merge", "-q", "--no-ff", "-m", "Merge branch 'redesign'", "redesign")
        self.g("branch", "-q", "-D", "redesign")
        verdict = conditions.evaluate(self.root, rule("branch_merged", "redesign", base))
        self.assertEqual(verdict["outcome"], "met")
        self.assertIn("a merge of redesign", verdict["reason"])

    def test_squash_then_deleted_needs_a_person(self):
        base = conditions.default_base(self.root)
        self.g("checkout", "-q", "-b", "redesign")
        self.commit("redesign work")
        self.g("checkout", "-q", "main")
        self.g("merge", "-q", "--squash", "redesign")
        self.g("commit", "-q", "-m", "Redesign the checkout (#12)")
        self.g("branch", "-q", "-D", "redesign")
        verdict = conditions.evaluate(self.root, rule("branch_merged", "redesign", base))
        self.assertEqual(verdict["outcome"], "needs_person")
        self.assertIn("squash", verdict["reason"])

    def test_similar_branch_name_not_confused(self):
        base = conditions.default_base(self.root)
        self.g("checkout", "-q", "-b", "redesign-v2")
        self.commit("v2 work")
        self.g("checkout", "-q", "main")
        self.g("merge", "-q", "--no-ff", "-m", "Merge branch 'redesign-v2'", "redesign-v2")
        self.assertEqual(self.outcome(rule("branch_merged", "redesign", base)), "needs_person")

    def test_remote_branch_only(self):
        remote = os.path.join(self.tmp, "remote.git")
        self.g("init", "-q", "--bare", remote, cwd=self.tmp)
        self.g("remote", "add", "origin", remote)
        self.g("push", "-q", "origin", "main")
        base = conditions.default_base(self.root)
        self.g("checkout", "-q", "-b", "redesign")
        self.commit("redesign work")
        self.g("push", "-q", "origin", "redesign")
        self.g("checkout", "-q", "main")
        self.g("branch", "-q", "-D", "redesign")
        self.assertEqual(self.outcome(rule("branch_merged", "redesign", base)), "not_met")
        self.g("merge", "-q", "--no-ff", "--no-edit", "origin/redesign")
        self.assertEqual(self.outcome(rule("branch_merged", "redesign", base)), "met")


class DefaultBranchTest(GitCase):
    def test_origin_head_wins(self):
        remote = os.path.join(self.tmp, "remote.git")
        self.g("init", "-q", "--bare", remote, cwd=self.tmp)
        self.g("push", "-q", remote, "main:trunk")
        self.g("symbolic-ref", "HEAD", "refs/heads/trunk", cwd=remote)
        clone = os.path.join(self.tmp, "clone")
        self.g("clone", "-q", "-b", "trunk", remote, clone, cwd=self.tmp)
        self.assertEqual(conditions.Git(clone).default_branch()[0], "origin/trunk")

    def test_master_and_none_and_detached(self):
        self.g("branch", "-m", "main", "master")
        self.assertEqual(conditions.Git(self.root).default_branch()[0], "master")
        self.g("branch", "-m", "master", "dev")
        self.assertIsNone(conditions.Git(self.root).default_branch())
        verdict = conditions.evaluate(self.root, rule("branch_merged", "x"))
        self.assertEqual(verdict["outcome"], "needs_person")
        self.g("branch", "-m", "dev", "main")
        self.g("checkout", "-q", "--detach")
        self.assertEqual(conditions.Git(self.root).default_branch()[0], "main")


class OtherConditionsTest(GitCase):
    def test_branch_and_tag_exists(self):
        self.assertEqual(self.outcome(rule("branch_exists", "release")), "not_met")
        self.g("branch", "release")
        self.assertEqual(self.outcome(rule("branch_exists", "release")), "met")
        self.assertEqual(self.outcome(rule("tag_exists", "v3.0")), "not_met")
        self.g("tag", "v3.0")
        self.assertEqual(self.outcome(rule("tag_exists", "v3.0")), "met")

    def test_paths(self):
        self.assertEqual(self.outcome(rule("path_missing", "legacy")), "met")
        os.makedirs(os.path.join(self.root, "legacy"))
        self.assertEqual(self.outcome(rule("path_missing", "legacy")), "not_met")
        self.assertEqual(self.outcome(rule("path_exists", "legacy")), "met")

    def test_dates(self):
        today = datetime.date(2026, 12, 5)
        for value, expected in (("2026-12-04", "met"), ("2026-12-05", "not_met"), ("2026-12-06", "not_met")):
            self.assertEqual(conditions.evaluate(self.root, rule("date", value), today=today)["outcome"], expected)

    def test_manual_and_none(self):
        self.assertEqual(self.outcome(rule("manual")), "manual")
        self.assertEqual(self.outcome(rule(None)), "not_met")


class NoGitTest(ProjectCase):
    def test_git_conditions_need_a_person(self):
        for kind in ("branch_merged", "branch_exists", "tag_exists"):
            verdict = conditions.evaluate(self.root, rule(kind, "x"))
            self.assertEqual(verdict["outcome"], "needs_person", kind)
        self.assertEqual(conditions.evaluate(self.root, rule("path_missing", "x"))["outcome"], "met")


class AnchorTest(GitCase):
    def test_scope_anchors(self):
        os.makedirs(os.path.join(self.root, "src", "api", "v1"))
        self.assertEqual(conditions.scope_anchors(self.root, ["src/**/*.test.ts"]), ["src"])
        self.assertEqual(conditions.scope_anchors(self.root, ["src/api/v1/**"]), ["src/api/v1"])
        self.assertEqual(conditions.scope_anchors(self.root, ["src/api/v1*/**"]), ["src/api"])
        self.assertEqual(conditions.scope_anchors(self.root, ["**/*.md", "web/**"]), [])

    def test_rename_hints(self):
        self.write("src/api/v1/handler.js", "x")
        self.write("docs/guide.md", "x")
        self.g("add", "-A")
        self.g("commit", "-q", "-m", "add")
        self.g("mv", "src/api/v1", "src/api/v2")
        self.g("mv", "docs/guide.md", "docs/handbook.md")
        self.g("commit", "-q", "-m", "rename")
        sha = self.g("rev-parse", "--short=7", "HEAD")
        self.assertEqual(conditions.rename_hint(self.root, "src/api/v1"), ("src/api/v2", sha))
        self.assertEqual(conditions.rename_hint(self.root, "docs/guide.md"), ("docs/handbook.md", sha))
        self.assertIsNone(conditions.rename_hint(self.root, "never/was"))
        self.assertEqual(conditions.missing_anchors(self.root, rule(None, anchors=["src/api/v1", "docs"])),
                         ["src/api/v1"])
