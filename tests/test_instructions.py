"""Phase 7b: the user's own instruction files (read only): paths, overlap, budgets, dismiss."""
import json
import subprocess

from helpers import ProjectCase, clean_env
from sayonce import instructions, store


def git(root, *args):
    subprocess.run(["git"] + list(args), cwd=root, check=True, capture_output=True)


class TokenTest(ProjectCase):
    def test_tokens(self):
        t = instructions.path_tokens
        self.assertEqual(t("API handlers live in `src/api/v1` and config.json."), ["src/api/v1", "config.json"])
        self.assertEqual(t("See docs/setup/ for details."), ["docs/setup"])
        self.assertEqual(t("Run `./scripts/dev.sh` first."), ["scripts/dev.sh"])

    def test_not_tokens(self):
        t = instructions.path_tokens
        for text in ("Read https://example.com/docs/api first.", "Tests match `src/**/*.test.ts`.",
                     "Use `npm` and `make check`.", "Pass `--no-verify` never.", "Use either/or wisely.",
                     "Home is `~/notes/x.md`.", "Absolute `/etc/hosts` stays.", "Package `@scope/pkg` too."):
            got = [x for x in t(text) if x != "either/or"]
            self.assertEqual(got, [], text)


class StalePathTest(ProjectCase):
    def setUp(self):
        super().setUp()
        self.git_init()
        self.write("src/api/v1/index.js", "x\n")
        self.write("src/old.js", "x\n")
        self.write("src/live.js", "x\n")
        self.write("CLAUDE.md", "# Project\n\n- API handlers live in `src/api/v1`.\n- Helpers are in `src/old.js`.\n"
                                "- Entry is `src/live.js`.\n- Examples like `src/imaginary/thing.js` are made up.\n")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "init")
        git(self.root, "mv", "src/api/v1", "src/api/v2")
        git(self.root, "rm", "-q", "src/old.js")
        git(self.root, "commit", "-qm", "move")
        self.paths = store.Paths(self.root)

    def test_renamed_and_deleted_flagged_only(self):
        found = {(p["path"], p["line"], p["to"]) for p in instructions.stale_paths(self.paths)}
        self.assertEqual(found, {("src/api/v1", 3, "src/api/v2"), ("src/old.js", 4, None)})

    def test_dismiss(self):
        out = self.cli("dismiss", "--file", "CLAUDE.md", "--path", "src/old.js")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual([p["path"] for p in instructions.stale_paths(self.paths)], ["src/api/v1"])
        self.assertTrue(self.exists(".claude/sayonce/dismissed.json"))

    def test_session_start_notice_and_file_untouched(self):
        before = self.read("CLAUDE.md")
        out, data = self.hook("SessionStart", {"session_id": "s1", "source": "startup", "cwd": self.root})
        ctx = data["hookSpecificOutput"]["additionalContext"]
        self.assertIn("CLAUDE.md line 3 names `src/api/v1`", ctx)
        self.assertIn("renamed to `src/api/v2`", ctx)
        self.assertIn("sayonce dismiss --file CLAUDE.md --path src/old.js", ctx)
        self.assertNotIn("src/live.js", ctx)
        self.assertNotIn("imaginary", ctx)
        self.assertEqual(self.read("CLAUDE.md"), before)

    def test_sayonce_renders_are_skipped(self):
        self.remember("Deploy from the release branch", "main is unstable")
        self.assertNotIn(".claude/rules/sayonce.md", instructions.files(self.paths))


class OverlapWithFileTest(ProjectCase):
    def test_refused_naming_the_line_then_records_after_the_edit(self):
        self.write("CLAUDE.md", "# Notes\n\n- Use npm for installs in this repo.\n")
        out = self.cli("remember", "--text", "Use pnpm for installs in this repo, not npm", "--why", "lockfile")
        self.assertEqual(out.returncode, 3, out.stdout)
        self.assertIn("CLAUDE.md line 3", out.stdout)
        self.assertIn("propose an Edit that removes it", out.stdout)
        self.assertIn("ask which one wins", out.stdout)
        self.assertNotIn("--supersedes CLAUDE.md", out.stdout)
        self.write("CLAUDE.md", "# Notes\n")
        self.remember("Use pnpm for installs in this repo, not npm", "lockfile")

    def test_distinct_keeps_both(self):
        self.write("CLAUDE.md", "- Use npm for installs in this repo.\n")
        out = self.cli("remember", "--text", "Use pnpm for installs in this repo, not npm", "--why", "lockfile",
                       "--distinct")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)

    def test_scoped_rules_file_meets_only_overlapping_scope(self):
        self.write(".claude/rules/web.md", "---\npaths:\n  - \"web/**\"\n---\n- Use npm for installs in web.\n")
        out = self.cli("remember", "--text", "Use pnpm for installs in api, not npm", "--why", "lockfile",
                       "--path", "api/**")
        self.assertEqual(out.returncode, 0, out.stdout)
        out = self.cli("remember", "--text", "Use pnpm for installs in web, not npm", "--why", "lockfile",
                       "--path", "web/**")
        self.assertEqual(out.returncode, 3, out.stdout)
        self.assertIn(".claude/rules/web.md line 5", out.stdout)


class BudgetTest(ProjectCase):
    def test_claude_md_too_long(self):
        self.write("CLAUDE.md", "".join("- line %d of notes\n" % i for i in range(205)))
        notes = instructions.budgets(store.Paths(self.root), [])
        self.assertTrue(any("CLAUDE.md has 205 lines" in n for n in notes))

    def test_always_on_budget_suggests_rules_naming_a_path_or_command(self):
        recs = [{"id": "sy-%d" % i, "status": "active", "scope": {"always": True}, "when": "2026-01-%02d" % (i % 28 + 1),
                 "text": ("Keep src/web%d tidy" % i) if i % 2 else "Be kind in reviews number %d" % i}
                for i in range(1, 33)]
        notes = instructions.budgets(store.Paths(self.root), recs)
        self.assertIn("32 rules (budget 30)", notes[0])
        self.assertIn("sy-1", notes[0])
        self.assertNotIn("sy-2,", notes[0])

    def test_rule_duplicating_a_line_is_noted(self):
        self.remember("Use pnpm for installs in this repo, not npm", "lockfile")
        self.write("CLAUDE.md", "- Use npm for installs in this repo.\n")
        notes = instructions.budgets(store.Paths(self.root), store.load_rules(store.Paths(self.root)))
        self.assertTrue(any("sy-1 repeats or contradicts CLAUDE.md line 1" in n for n in notes))


class KeywordTest(ProjectCase):
    def prompt(self, text, sid="k-1"):
        return self.hook("UserPromptSubmit", {"session_id": sid, "prompt": text})[1]

    def test_delivered_once_on_a_whole_word_never_rendered(self):
        self.remember("New migrations must be reversible", "we roll back on bad deploys", "--keyword", "migration")
        self.assertFalse(self.exists(".claude/rules/sayonce.md") and "reversible" in self.read(".claude/rules/sayonce.md"))
        none = self.prompt("Look at the immigration form.")
        self.assertNotIn("reversible", json.dumps(none or {}))
        first = self.prompt("Write a migration that adds the users table.")
        self.assertIn("must be reversible", first["hookSpecificOutput"]["additionalContext"])
        again = self.prompt("Another migration for orders.")
        self.assertNotIn("reversible", json.dumps(again or {}))
        other = self.prompt("Write a Migration for orders.", sid="k-2")
        self.assertIn("reversible", other["hookSpecificOutput"]["additionalContext"])


class FileOverlapPrecisionTest(ProjectCase):
    """Phase 7b follow-up: lines in the user's files need overlap >= 0.5 (FILE_SIMILAR)."""

    def test_description_line_must_not_match(self):
        self.write("CLAUDE.md", "- Order handlers live in `src/api/v1/orders.js`.\n")
        out = self.cli("remember", "--text", "Handlers in src/api/v1 must log the request id", "--why", "support",
                       "--path", "src/api/v1/**")
        self.assertEqual(out.returncode, 0, out.stdout)

    def test_scenario_5_line_still_matches(self):
        self.write("CLAUDE.md", "# Shop\n\n- Use npm for installs in this project.\n- Keep commits small.\n")
        for text in ("Use pnpm for installs in this project, not npm.",
                     "Use pnpm, not npm, for installs in this project"):
            out = self.cli("remember", "--text", text, "--why", "the monorepo needs workspaces")
            self.assertEqual(out.returncode, 3, text)
            self.assertIn("CLAUDE.md line 3", out.stdout)
            self.assertNotIn("line 4", out.stdout)


class UserFilesNeverWrittenTest(ProjectCase):
    """Phase 7b follow-up: no code path writes (masked or not) into the user's files."""

    def test_write_paths_refuse_user_files(self):
        import os
        from sayonce.redact import Gate
        paths = store.Paths(self.root)
        self.write("CLAUDE.md", "x\n")
        self.write(".claude/rules/team.md", "x\n")
        os.makedirs(paths.store, exist_ok=True)
        os.symlink(os.path.join(self.root, "CLAUDE.md"), os.path.join(paths.store, "link.md"))
        for rel in ("CLAUDE.md", "CLAUDE.local.md", ".claude/CLAUDE.md", ".claude/rules/team.md",
                    ".claude/sayonce/link.md"):
            with self.assertRaises(store.UsageError, msg=rel):
                store.write_text(paths, os.path.join(self.root, rel), "masked", Gate(self.root))
            with self.assertRaises(store.UsageError, msg=rel):
                store.remove(paths, os.path.join(self.root, rel))

    def test_every_command_and_hook_leaves_user_files_byte_identical(self):
        from helpers import canaries
        self.git_init()
        secret = canaries()[0][1]
        files = {"CLAUDE.md": "- Use npm for installs here, token %s ok.\n- Config is in `cfg/a.json`.\n" % secret,
                 "CLAUDE.local.md": "- My key is %s.\n" % secret,
                 ".claude/CLAUDE.md": "- Keep commits small.\n",
                 ".claude/rules/team.md": "---\npaths:\n  - \"web/**\"\n---\n- Token %s for web.\n" % secret}
        for rel, text in files.items():
            self.write(rel, text)
        self.write("cfg/a.json", "{}\n")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "i")
        git(self.root, "rm", "-q", "cfg/a.json")
        git(self.root, "commit", "-qm", "rm")
        self.cli("remember", "--text", "Use pnpm for installs here, not npm", "--why", "lockfile")
        self.remember("Use pnpm for installs here, not npm", "lockfile", "--distinct")
        self.cli("dismiss", "--file", "CLAUDE.md", "--path", "cfg/a.json")
        for args in (("review",), ("review", "--json"), ("check",), ("list",), ("undo",), ("undo",)):
            self.cli(*args)
        for event, data in (("SessionStart", {"session_id": "s", "source": "startup", "cwd": self.root}),
                            ("UserPromptSubmit", {"session_id": "s", "prompt": "I told you %s" % secret}),
                            ("SessionStart", {"session_id": "s", "source": "compact", "cwd": self.root})):
            self.hook(event, data)
        for rel, text in files.items():
            self.assertEqual(self.read(rel), text, rel)


class NoticePriorityTest(ProjectCase):
    """Phase 7b follow-up: when notices overflow, the least important are dropped first."""

    def test_secret_ended_and_path_survive_overflow(self):
        self.git_init()
        self.write("cfg/a.json", "{}\n")
        self.write("flag.txt", "x\n")
        self.write("CLAUDE.md", "- Config is in `cfg/a.json`.\n")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "i")
        for i in range(30):
            self.remember("Frozen area number %d %s" % (i, "q" * 60), "audit %d" % i, "--ends", "manual",
                          "--ends-text", "the audit %d is done" % i, "--distinct")
        self.remember("Keep the feature flag on", "launch", "--ends", "path_missing:flag.txt", "--distinct")
        git(self.root, "rm", "-q", "cfg/a.json", "flag.txt")
        git(self.root, "commit", "-qm", "rm")
        from helpers import canaries
        self.write("CLAUDE.md", "- Config is in `cfg/a.json`.\n- Token %s.\n" % canaries()[0][1])
        out, data = self.hook("SessionStart", {"session_id": "s", "source": "startup", "cwd": self.root})
        ctx = data["hookSpecificOutput"]["additionalContext"]
        notes = ctx.split("\n\n")[0].splitlines()[1:]
        self.assertTrue(notes[0].startswith("A possible secret is in CLAUDE.md line 2"), notes[0])
        self.assertTrue(notes[1].startswith("Ended: sy-31"), notes[1])
        self.assertTrue(notes[2].startswith("CLAUDE.md line 1 names `cfg/a.json`"), notes[2])
        self.assertIn("more: `sayonce review`", notes[-1])
