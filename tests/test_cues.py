import json
import os
import unittest

import helpers  # noqa: F401  (puts solution/ on sys.path)
from sayonce import cues

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures", "cues.json")


class CueFixtureTest(unittest.TestCase):
    def test_precision_and_recall(self):
        with open(FIXTURES) as f:
            data = json.load(f)
        tp = sum(cues.detect(p)["flagged"] for p in data["decision"])
        fp_task = [p for p in data["task"] if cues.detect(p)["flagged"]]
        fp_talk = [p for p in data["small_talk"] if cues.detect(p)["flagged"]]
        fp = len(fp_task) + len(fp_talk)
        recall = tp / float(len(data["decision"]))
        precision = tp / float(tp + fp) if tp + fp else 1.0
        print("\ncue detector: recall %.0f%% (%d/%d), precision %.0f%% (%d false positives in %d)"
              % (recall * 100, tp, len(data["decision"]), precision * 100, fp,
                 len(data["task"]) + len(data["small_talk"])))
        self.assertGreaterEqual(recall, 0.9)
        self.assertGreaterEqual(precision, 0.8)
        self.assertEqual(fp_talk, [])


class CueRulesTest(unittest.TestCase):
    def flagged(self, prompt):
        return cues.detect(prompt)["flagged"]

    def test_ignored_parts(self):
        self.assertFalse(self.flagged("/sayonce:remember from now on use pnpm"))
        self.assertFalse(self.flagged("Here is the log:\n```\nfrom now on never retry\n```\nwhat happened"))
        self.assertFalse(self.flagged("> from now on we use pnpm\nis this quote right"))
        self.assertFalse(self.flagged("x " * 2100 + " from now on use pnpm"))

    def test_questions_and_descriptions(self):
        self.assertFalse(self.flagged("Should we always use pnpm?"))
        self.assertFalse(self.flagged("It always fails on the first run"))
        self.assertTrue(self.flagged("We always run the linter before committing."))

    def test_weak_cues_need_a_second_signal(self):
        self.assertFalse(self.flagged("Don't change anything yet."))
        self.assertTrue(self.flagged("Don't change src/gen, it is generated."))
        self.assertTrue(self.flagged("Don't touch the checkout until the redesign lands."))

    def test_bad_input(self):
        for value in (None, "", "   ", 42):
            self.assertEqual(cues.detect(value), {"flagged": False, "kinds": [], "override": False, "override_ids": [],
                                                  "session": False, "correction": False})


class SessionAndCorrectionCueTest(unittest.TestCase):
    def test_session_wording(self):
        for text in ("For this session, skip the slow tests.", "Just this session, use the staging API.",
                     "For now, don't touch the migrations folder because it is being rewritten.",
                     "Today we use the mock server instead of the real one."):
            found = cues.detect(text)
            self.assertTrue(found["flagged"] and found["session"], text)
        for text in ("From now on we use pnpm.", "What did we do today?", "Is this session still open?"):
            self.assertFalse(cues.detect(text)["session"], text)

    def test_corrections(self):
        for text in ("I told you not to run npm test.", "I already said we use pnpm.",
                     "How many times do I have to say it", "Again, don't edit the generated files.",
                     "You did it again!", "Like I said, make check."):
            self.assertTrue(cues.detect(text)["correction"], text)
        for text in ("Run it again.", "Try again with the new flag.", "Do it again please.",
                     "Tell you what, let's ship it."):
            self.assertFalse(cues.detect(text)["correction"], text)
