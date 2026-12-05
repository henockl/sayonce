import json
import os
import unittest

import helpers  # noqa: F401
from sayonce import match

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures", "overlap.json")
EVERYWHERE = {"always": True}


def rule(text, scope=None, rid="x", instead=None):
    return {"id": rid, "text": text, "scope": scope or EVERYWHERE, "instead": instead}


def paths(*globs):
    return {"always": False, "paths": list(globs)}


def commands(*pats):
    return {"always": False, "commands": list(pats)}


class OverlapFixtureTest(unittest.TestCase):
    def test_fixture_pairs(self):
        with open(FIXTURES) as f:
            data = json.load(f)
        lines = []
        for label in ("similar", "opposite", "unrelated"):
            for a, b in data[label]:
                hit = match.overlaps(rule(b, rid="new"), [rule(a)])
                s, _ = match.score(rule(a), rule(b))
                lines.append("%-9s %.2f %s | %s" % (label, s, a, b))
                self.assertEqual(bool(hit), label != "unrelated", (label, a, b, s))
        print("\noverlap scores:\n  " + "\n  ".join(lines))


class NormaliseTest(unittest.TestCase):
    def test_words_and_stems(self):
        self.assertEqual(match.words("Always run the tests"), {"run", "test"})
        self.assertEqual(match.words("using dependencies"), {"use", "dependency"})

    def test_polarity(self):
        self.assertTrue(match.negative("Don't use npm"))
        self.assertTrue(match.negative("Never squash merges"))
        self.assertTrue(match.negative("Logs must not include emails"))
        self.assertFalse(match.negative("Use pnpm, not npm"))
        self.assertFalse(match.negative("Use bun instead of pnpm"))

    def test_opposite_label_and_order(self):
        found = match.overlaps(rule("Don't mock the database", rid="new"),
                               [rule("Mock the database in tests", rid="sy-1"),
                                rule("Mock the database", rid="sy-2"),
                                rule("Use pnpm", rid="sy-3")])
        self.assertEqual([f["rule"]["id"] for f in found], ["sy-2", "sy-1"])
        self.assertEqual(found[0]["relation"], "opposite")

    def test_at_most_three(self):
        active = [rule("Use pnpm not npm", rid="sy-%d" % i) for i in range(6)]
        self.assertEqual(len(match.overlaps(rule("Use pnpm", rid="new"), active)), 3)


class ScopeTest(unittest.TestCase):
    def test_everywhere_meets_everything(self):
        for other in (EVERYWHERE, paths("src/**"), commands("npm *"), {"keywords": ["deploy"]}):
            self.assertTrue(match.scopes_meet(EVERYWHERE, other))
            self.assertTrue(match.scopes_meet(other, EVERYWHERE))

    def test_paths(self):
        self.assertTrue(match.scopes_meet(paths("src/**"), paths("src/api/**")))
        self.assertTrue(match.scopes_meet(paths("src/api/*.ts"), paths("src/api/orders.ts")))
        self.assertTrue(match.scopes_meet(paths("**/*.md"), paths("docs/**")))
        self.assertFalse(match.scopes_meet(paths("src/**"), paths("web/**")))
        self.assertFalse(match.scopes_meet(paths("src/api/**"), paths("src/web/**")))
        self.assertFalse(match.scopes_meet(paths("pages/checkout"), paths("pages/cart")))

    def test_commands_and_mixed(self):
        self.assertTrue(match.scopes_meet(commands("npm install*"), commands("npm *")))
        self.assertFalse(match.scopes_meet(commands("npm *"), commands("git push*")))
        self.assertFalse(match.scopes_meet(paths("src/**"), commands("npm *")))

    def test_separate_scopes_never_compared(self):
        same = "Use pnpm, not npm"
        self.assertEqual(match.overlaps(rule(same, paths("src/**"), "new"), [rule(same, paths("web/**"))]), [])
        self.assertEqual(len(match.overlaps(rule(same, paths("src/**"), "new"), [rule(same, paths("src/a/**"))])), 1)
