import json
import os
import subprocess

from helpers import ProjectCase
from sayonce import failures, state, store
from sayonce.redact import Gate

PAIRS = os.path.join(os.path.dirname(__file__), "fixtures", "pairs.json")


class ParseTest(ProjectCase):
    def test_error_lines(self):
        cases = [
            ("Exit code 1\n\n> t@1.0.0 test\n> jest\n\nsh: jest: command not found\nnpm ERR! code ELIFECYCLE",
             (1, "sh: jest: command not found")),
            ("Exit code 1\nTraceback (most recent call last):\n  File \"a.py\", line 1, in <module>\n"
             "ModuleNotFoundError: No module named 'requests'", (1, "ModuleNotFoundError: No module named 'requests'")),
            ("Exit code 127\nzsh: command not found: pnpmx", (127, "zsh: command not found: pnpmx")),
            ("Exit code 2\nls: /nope: No such file or directory", (2, "ls: /nope: No such file or directory")),
            ("Exit code 1\nall quiet", (1, "all quiet")),
        ]
        for error, expected in cases:
            self.assertEqual(failures.parse(error), expected)
        self.assertIsNone(failures.parse("sayonce: blocked"))
        self.assertIsNone(failures.parse(None))
        self.assertLessEqual(len(failures.parse("Exit code 1\nerror " + "x" * 400)[1]), failures.ERROR_LINE_MAX)

    def test_skeleton_drops_values(self):
        self.assertEqual(failures.shape("git commit -m 'a long message'")["pattern"], "git commit")
        self.assertEqual(failures.shape("npm test -- --grep=foo")["flags"], ["--grep"])
        self.assertEqual(failures.shape("curl -H 'Authorization: x' https://a")["pattern"], "curl")
        self.assertEqual(failures.shape("python -m pytest tests -x")["core"], ["pytest", "tests"])


class PairingSetTest(ProjectCase):
    def run_case(self, case):
        root = os.path.join(self.tmp, "p-" + case["name"].replace(" ", "-").replace(">", "").replace(",", ""))
        os.makedirs(root)
        subprocess.run(["git", "init", "-q"], cwd=root)
        for rel in case.get("exists", []) + ["src/a.py"]:
            path = os.path.join(root, rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            open(path, "w").close()
        subprocess.run(["git", "add", "-A"], cwd=root)
        paths, gate = store.Paths(root), Gate(None, {})
        state.ensure(paths, gate)
        failures.record_failure(paths, gate, "s", case["fail"], case["error"])
        for rel, tracked in case.get("edits", []):
            open(os.path.join(root, rel), "w").close()
            failures.note_edit(paths, gate, "s", rel)
        got = None
        for command in case["ok"]:
            got = failures.take_pair(paths, gate, "s", command)
            if got:
                break
        return got

    def test_u10_set(self):
        with open(PAIRS) as f:
            cases = json.load(f)["cases"]
        lines, correct, false_pairs, missed = [], 0, 0, 0
        for case in cases:
            got = self.run_case(case)
            kind = got["kind"] if got else None
            if kind == case["expect"]:
                correct += 1
            elif kind and not case["expect"]:
                false_pairs += 1
            else:
                missed += 1
            lines.append("%-6s %-12s %s" % ("ok" if kind == case["expect"] else "WRONG", kind, case["name"]))
            self.assertEqual(kind, case["expect"], case["name"])
            if got and case.get("files"):
                self.assertEqual(got["failure"]["files"], case["files"])
        print("\npairing set: %d correct, %d false pairs, %d missed of %d\n  %s"
              % (correct, false_pairs, missed, len(cases), "\n  ".join(lines)))


class SessionStateTest(ProjectCase):
    def setUp(self):
        super().setUp()
        self.paths, self.g = store.Paths(self.root), Gate(None, {})
        state.ensure(self.paths, self.g)

    def test_cap_and_window(self):
        for i in range(8):
            failures.record_failure(self.paths, self.g, "s", "tool%d run" % i, "Exit code 1\nerr")
        self.assertEqual(len(state.load_session(self.paths, "s")["failures"]), failures.MAX_UNPAIRED)
        data = state.load_session(self.paths, "s")
        for f in data["failures"]:
            f["at"] -= failures.WINDOW_SECONDS + 1
        state.save_session(self.paths, "s", data, self.g)
        self.assertIsNone(failures.take_pair(self.paths, self.g, "s", "npx tool7 run"))
        self.assertEqual(state.load_session(self.paths, "s")["failures"], [])

    def test_sessions_apart(self):
        failures.record_failure(self.paths, self.g, "a", "npm test", "Exit code 1\njest: not found")
        self.assertIsNone(failures.take_pair(self.paths, self.g, "b", "pnpm test"))
        self.assertEqual(failures.take_pair(self.paths, self.g, "a", "pnpm test")["kind"], "tool_swap")
        self.assertIsNone(failures.take_pair(self.paths, self.g, "a", "pnpm test"))  # consumed

    def test_needs_file_names_it_only(self):
        subprocess.run(["git", "init", "-q"], cwd=self.root)
        failures.record_failure(self.paths, self.g, "s", "npm run dev", "Exit code 1\nError: DATABASE_URL is missing")
        self.write(".env", "DATABASE_URL=marker-from-the-env-file")
        failures.note_edit(self.paths, self.g, "s", ".env")
        pair = failures.take_pair(self.paths, self.g, "s", "npm run dev")
        line = failures.proposal(pair, [])
        self.assertIn("`.env` was created or changed (not tracked by git)", line)
        self.assertIn('--text "npm run dev needs .env to exist first"', line)
        self.assertNotIn("marker-from-the-env-file", line + json.dumps(state.load_session(self.paths, "s")))

    def test_check_does_not_catch_the_working_form(self):
        from sayonce import match
        failures.record_failure(self.paths, self.g, "s", "python -m pytest", "Exit code 1\nNo module named pytest")
        line = failures.proposal(failures.take_pair(self.paths, self.g, "s", "uv run python -m pytest"), [])
        self.assertIn("only commands that start with `python -m pytest`, so `uv run python -m pytest` is not affected", line)
        self.assertFalse(match.command_match("python -m pytest", "uv run python -m pytest"))

    def test_paths_shortened(self):
        home = os.path.expanduser("~")
        error = "Exit code 1\nerror: %s/src/x.py not found (see %s/.npm/log)" % (os.path.realpath(self.root), home)
        f = failures.record_failure(self.paths, self.g, "s", "npm test", error)
        self.assertEqual(f["error_line"], "error: ./src/x.py not found (see ~/.npm/log)")

    def test_no_git_every_edit_cancels(self):
        failures.record_failure(self.paths, self.g, "s", "npm test", "Exit code 1\nx")
        failures.note_edit(self.paths, self.g, "s", ".env")
        self.assertIsNone(failures.take_pair(self.paths, self.g, "s", "pnpm test"))

    def test_proposal_text(self):
        failures.record_failure(self.paths, self.g, "s", "npm test", "Exit code 1\nsh: jest: \"not\" found")
        pair = failures.take_pair(self.paths, self.g, "s", "pnpm test")
        line = failures.proposal(pair, [])
        self.assertIn('`npm test` failed (sh: jest: "not" found) and `pnpm test` worked', line)
        self.assertIn("--why \"npm test fails here: sh: jest: 'not' found\"", line)
        self.assertIn('--kind learned --text "Use pnpm test, not npm test"', line)
        self.assertIn('--command "npm test" --check-command "npm test" --instead "run pnpm test"', line)
        self.assertIn("tell the user in one line", line)
        learned = [{"status": "active", "scope": {"commands": ["npm test"]}}]
        self.assertIsNone(failures.proposal(pair, learned))
