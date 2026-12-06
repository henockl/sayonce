"""Paths, globs and anchors the user gives are kept exactly or refused with a glob hint, never
masked (a masked path silently stops matching). Real-world generated names must pass."""
import json
import unittest

from helpers import ProjectCase, canaries
from sayonce import store
from sayonce.redact import Gate, SecretRefused

RANDOM = "Q7v9Lm2Kp4" + "Rt8Zx1Wb6N" + "c3Hd5Fg0Js2A"

# Generated names that look odd but aren't secrets: each must be kept exactly.
MUST_PASS = [
    # hashed build output
    "dist/assets/index-B3kL9xQ2.js",
    "dist/main.0123456789abcdef0123456789abcdef.js",
    ".next/static/chunks/pages/_app-3f9a1c2e4b5d6f70.js",
    "public/build/component---src-pages-index-js-3d7f9b8a1c2e4f5a6b7c.js",
    "build/static/css/main.8c7d5e4f.chunk.css",
    # migrations (timestamps and revision ids)
    "db/migrate/20240101120000_add_users_table.rb",
    "prisma/migrations/20231004123456_init/migration.sql",
    "app/migrations/0001_initial.py",
    "alembic/versions/1a2b3c4d5e6f_add_orders_table.py",
    "migrations/20231201093000-create-orders-and-line-items.js",
    # UUID folders and SHAs
    "uploads/550e8400-e29b-41d4-a716-446655440000/avatar.png",
    "vendor/cache/a1b2c3d4e5f60718293a4b5c6d7e8f9012345678",
    ".git/objects/ab/cdef0123456789abcdef0123456789abcdef01",
    "snapshots/sha256-9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08.json",
    # framework names and long real names
    "node_modules/@nestjs/core/index.js",
    "src/app/(marketing)/[slug]/page.tsx",
    "src/__generated__/graphql/GetUserProfileQueryDocument.graphql.ts",
    "src/components/UserProfileCardContainerWithHooks2.tsx",
    "packages/eslint-plugin-react-hooks-exhaustive-deps/src/index.ts",
    "src/main/java/com/example/orders/OrderLineItemRepositoryImplementation.java",
    ".svelte-kit/generated/client/nodes/0.js",
    "src/api/**/*.test.ts",
]

# Random-looking parts: refused deliberately, with a glob hint.
MUST_REFUSE = [
    ("storage/xY9aKq2Lm8Pz4Rt7Wb1Nc6Hd3Fg0Js5V/file.bin", "storage/*/file.bin"),
    ("uploads/%s.png" % RANDOM, "uploads/*"),
    ("keys/%s" % RANDOM, "keys/*"),
]


class GuardPathTest(unittest.TestCase):
    def setUp(self):
        self.g = Gate(None, {})

    def test_generated_names_pass_unchanged(self):
        for path in MUST_PASS:
            self.assertEqual(store.guard_path(self.g, path, "--path"), path, path)

    def test_random_parts_are_refused_with_a_glob_hint(self):
        for path, hint in MUST_REFUSE:
            with self.assertRaises(SecretRefused) as cm:
                store.guard_path(self.g, path, "--path")
            msg = str(cm.exception)
            self.assertIn("use a glob for it instead: --path " + hint, msg)
            self.assertNotIn("xY9aKq2Lm8Pz4Rt7Wb1Nc6Hd3Fg0Js5V", msg)
            self.assertNotIn(RANDOM, msg)

    def test_known_token_shapes_in_a_path_are_refused(self):
        for name, text, fragment in canaries():
            if "/" in text or "\n" in text or " " in text or ":" in text:
                continue
            with self.assertRaises(SecretRefused, msg=name):
                store.guard_path(self.g, "config/%s/settings.json" % text, "--anchor")

    def test_free_text_still_masks(self):
        self.assertEqual(self.g.scrub("see uploads/%s.png here" % RANDOM)[0],
                         "see uploads/[secret removed].png here")


class PathFlagsEndToEndTest(ProjectCase):
    def setUp(self):
        super().setUp()
        self.git_init()

    def rule(self, rule_id):
        return json.loads(self.cli("show", rule_id, "--json").stdout)

    def test_generated_names_are_kept_exactly(self):
        for i, path in enumerate(MUST_PASS[:6], 1):
            self.write(path, "x\n")   # an anchor names something that exists
            out = self.cli("remember", "--text", "Never edit generated file number %d by hand" % i,
                           "--why", "it is rebuilt", "--check-path", path, "--anchor", path,
                           "--ends", "path_missing:" + path, "--distinct")
            self.assertEqual(out.returncode, 0, out.stderr)
            rec = self.rule("sy-%d" % i)
            self.assertEqual(rec["check"]["pattern"], path)
            self.assertIn(path, rec["anchors"])
            self.assertEqual(rec["ends"]["value"], path)
        self.assertNotIn("[secret removed]", self.all_kept_text())

    def test_each_path_flag_refuses_with_exit_4(self):
        bad = "uploads/%s/x.png" % RANDOM
        self.write(bad, "x\n")
        for args in (["--path", bad], ["--anchor", bad], ["--check-path", bad], ["--ends", "path_missing:" + bad]):
            out = self.cli("remember", "--text", "Leave the uploads alone", "--why", "users' files", *args)
            self.assertEqual(out.returncode, 4, args)
            self.assertIn("uploads/*/x.png", out.stderr)
            self.assertIn("nothing was written", out.stderr)
            self.assertNotIn(RANDOM, out.stderr + out.stdout)
        self.assertFalse(self.exists(".claude/sayonce/rules/sy-1.json"))
        self.assertNotIn(RANDOM, self.all_kept_text())

    def test_the_glob_from_the_hint_works(self):
        out = self.cli("remember", "--text", "Leave the uploads alone", "--why", "users' files",
                       "--check-path", "uploads/*/x.png")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(self.rule("sy-1")["check"]["pattern"], "uploads/*/x.png")

    def test_dismiss_refuses_too(self):
        out = self.cli("dismiss", "--file", "CLAUDE.md", "--path", "keys/%s" % RANDOM)
        self.assertEqual(out.returncode, 4)
        self.assertNotIn(RANDOM, self.all_kept_text())


if __name__ == "__main__":
    unittest.main()
