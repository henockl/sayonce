import json
import os
import subprocess

from helpers import ProjectCase, canaries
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


class PipedFailureTest(ProjectCase):
    POSITIVE = [
        # the two missed trial cases (trial7, scenario 4)
        ("ls -a && python -m pytest 2>&1 | tail -30",
         "/opt/homebrew/opt/python@3.14/bin/python3.14: No module named pytest\n", "python -m pytest"),
        ("python -m pytest 2>&1 | tail -30",
         "Traceback (most recent call last):\n  File \"x\", line 1\nModuleNotFoundError: No module named 'calc'\n",
         "python -m pytest"),
        ("npm test 2>&1 | tail -5", "\n> t@1 test\n> jest\n\nsh: jest: command not found\n", "npm test"),
        ("pnpm build | head", " ERR_PNPM_NO_SCRIPT  Missing script: build\n", "pnpm build"),
        ("node app.js 2>&1 | tail", "Error: Cannot find module 'express'\nCannot find module 'express'\n", "node app.js"),
    ]
    NEGATIVE = [
        ("npm run lint 2>&1 | tail -3", "Found 0 errors.\n0 errors, 0 warnings\n"),
        ("grep -rn error src | head", "src/a.py:3: raise ValueError('No such file or directory')\n"
                                     "src/b.js:9:   // command not found handling\n"),
        ("tail -50 app.log | grep -i error",
         "2026-12-05 10:00:01 ERROR open failed: No such file or directory\n"
         "2026-12-05 10:00:02 worker said \"Traceback (most recent call last)\"\n"),
        ("npm test", "sh: jest: command not found\n"),  # no pipe: never inferred
        ("make check || echo failed", "sh: make: command not found\nfailed\n"),  # `||` is not a pipe
        ("echo done | cat", "everything fine: Traceback mentioned mid-line\n"),
    ]

    def test_positives(self):
        for command, output, pattern in self.POSITIVE:
            found = failures.piped_failure(command, output)
            self.assertIsNotNone(found, command)
            self.assertEqual(failures.shape(found[0])["pattern"], pattern, command)

    def test_negatives(self):
        for command, output in self.NEGATIVE:
            self.assertIsNone(failures.piped_failure(command, output), command)

    def test_inferred_pairs_through_hooks(self):
        self.git_init()
        self.hook("PostToolUse", {"session_id": "s", "tool_name": "Bash",
                                  "tool_input": {"command": "python -m pytest 2>&1 | tail -30"},
                                  "tool_response": {"stdout": "/usr/bin/python3: No module named pytest\n"}})
        f = state.load_session(store.Paths(self.root), "s")["failures"][0]
        self.assertTrue(f["inferred"])
        self.assertIsNone(f["exit"])
        out, data = self.hook("PostToolUse", {"session_id": "s", "tool_name": "Bash",
                                              "tool_input": {"command": "uv run python -m pytest"},
                                              "tool_response": {"stdout": "1 passed"}})
        line = data["hookSpecificOutput"]["additionalContext"]
        self.assertIn("`python -m pytest` failed (/usr/bin/python3: No module named pytest)", line)
        self.assertNotIn("pipefail", line)


class NeedsEnvTest(ProjectCase):
    """Phase 8: the same command works with variables set in front of it (user's conditions 1-2)."""

    def setUp(self):
        super().setUp()
        self.git_init()
        self.write("src/app.js", "x\n")
        subprocess.run(["git", "add", "-A"], cwd=self.root, check=True)
        subprocess.run(["git", "commit", "-qm", "i"], cwd=self.root, check=True)
        self.paths, self.g = store.Paths(self.root), Gate(self.root)
        state.ensure(self.paths, self.g)

    def pair(self, ok, fail="npm run e2e"):
        failures.record_failure(self.paths, self.g, "s", fail, "Exit code 1\nError: connect ECONNREFUSED 127.0.0.1:4010")
        return failures.take_pair(self.paths, self.g, "s", ok)

    def test_common_value_under_a_plain_name_is_kept(self):
        p = self.pair("MOCK_PAYMENTS=1 npm run e2e")
        self.assertEqual(p["kind"], "needs_env")
        line = failures.proposal(p, [])
        self.assertIn('--text "Run npm run e2e with MOCK_PAYMENTS=1 set"', line)
        self.assertIn('--command "npm run e2e" --instead "run MOCK_PAYMENTS=1 npm run e2e"', line)
        self.assertNotIn('--check-command "', line)  # checks ignore variables: it would stop the fix too

    def test_common_values_list(self):
        for value in ("true", "test", "8080", "localhost:5432", "production"):
            self.assertEqual(failures.env_shown("APP_MODE", value), ("APP_MODE=%s" % value, True), value)

    def test_secret_name_keeps_only_the_name(self):
        secret = canaries()[0][1]
        p = self.pair("API_TOKEN=%s npm run e2e" % secret)
        self.assertEqual(p["kind"], "needs_env")
        line = failures.proposal(p, [])
        self.assertIn("API_TOKEN (value not stored)", line)
        self.assertIn('--instead "set API_TOKEN (value not stored) first, then run npm run e2e"', line)
        self.assertNotIn(canaries()[0][2], line + json.dumps(state.load_session(self.paths, "s")))
        # A secret-looking name keeps only the name even with a common value.
        self.assertEqual(failures.env_shown("DB_PASSWORD", "postgres")[1], False)
        self.assertEqual(failures.env_shown("API_TOKEN", "1")[1], False)

    def test_random_value_under_a_harmless_name_keeps_only_the_name(self):
        p = self.pair("MODE=x7Kq9Lm2Pz npm run e2e")
        line = failures.proposal(p, [])
        self.assertIn("MODE (value not stored)", line)
        self.assertNotIn("x7Kq9Lm2Pz", line)

    def test_pairs_only_with_added_variables(self):
        self.assertIsNone(self.pair("npm run e2e"))  # the same command, nothing added
        self.assertIsNone(self.pair("MOCK=1 npm run e2e", fail="MOCK=1 npm run e2e"))  # already set
        p = self.pair("MOCK=1 REGION=local npm run e2e", fail="MOCK=1 npm run e2e")
        self.assertEqual(p["env"], ["REGION=local"])
        self.assertIsNone(self.pair("MOCK=1 npm run lint"))  # another command
        self.assertEqual(self.pair("MOCK=1 make e2e")["kind"], "tool_swap")  # same task, another runner

    def test_a_tracked_edit_in_between_cancels(self):
        failures.record_failure(self.paths, self.g, "s", "npm run e2e", "Exit code 1\nError: x")
        failures.note_edit(self.paths, self.g, "s", "src/app.js")
        self.assertIsNone(failures.take_pair(self.paths, self.g, "s", "MOCK_PAYMENTS=1 npm run e2e"))

    def test_through_hooks_and_the_working_command_is_not_blocked(self):
        self.hook("PostToolUseFailure", {"session_id": "s", "tool_name": "Bash",
                                         "tool_input": {"command": "npm run e2e"},
                                         "error": "Exit code 1\nError: connect ECONNREFUSED 127.0.0.1:4010"})
        out, data = self.hook("PostToolUse", {"session_id": "s", "tool_name": "Bash",
                                              "tool_input": {"command": "MOCK_PAYMENTS=1 npm run e2e"},
                                              "tool_response": {"stdout": "e2e: 3 passed"}})
        line = data["hookSpecificOutput"]["additionalContext"]
        self.assertIn("worked with MOCK_PAYMENTS=1 set in front", line)
        self.remember("Run npm run e2e with MOCK_PAYMENTS=1 set", "it fails without it", "--kind", "learned",
                      "--command", "npm run e2e", "--instead", "run MOCK_PAYMENTS=1 npm run e2e")
        reasons = []
        for _ in range(3):  # the rule is shown once (a pause), and the working command is never blocked
            out, data = self.hook("PreToolUse", {"session_id": "s2", "tool_name": "Bash",
                                                 "tool_input": {"command": "MOCK_PAYMENTS=1 npm run e2e"}})
            hso = (data or {}).get("hookSpecificOutput") or {}
            if hso.get("permissionDecision") == "deny":
                reasons.append(hso["permissionDecisionReason"])
        self.assertLessEqual(len(reasons), 1)
        self.assertTrue(all(r.startswith("sayonce: before") for r in reasons), reasons)


class TaskRunnerTest(ProjectCase):
    """Phase 8: the same task name across task runners is one task (user's rule)."""

    def setUp(self):
        super().setUp()
        self.git_init()
        self.write("src/app.js", "x\n")
        subprocess.run(["git", "add", "-A"], cwd=self.root, check=True)
        subprocess.run(["git", "commit", "-qm", "i"], cwd=self.root, check=True)
        self.paths, self.g = store.Paths(self.root), Gate(self.root)
        state.ensure(self.paths, self.g)

    def pair(self, fail, ok):
        failures.record_failure(self.paths, self.g, "s", fail, "Exit code 1\nError: it failed")
        got = failures.take_pair(self.paths, self.g, "s", ok)
        state.update_session(self.paths, "s", self.g, lambda d: d.update(failures=[]))
        return got["kind"] if got else None

    def test_pairs(self):
        self.assertEqual(self.pair("npm run e2e", "make e2e"), "tool_swap")
        self.assertEqual(self.pair("rake test", "bundle exec rake test"), "tool_swap")
        for fail, ok in (("make lint", "just lint"), ("yarn build", "pnpm run build"), ("just db", "npm run db"),
                         ("pnpm e2e", "rake e2e")):
            self.assertEqual(self.pair(fail, ok), "tool_swap", (fail, ok))

    def test_does_not_pair(self):
        self.assertIsNone(self.pair("npm run build", "make test"))
        self.assertIsNone(self.pair("pnpm e2e", "pnpm run e2e"))  # the same runner, written differently
        self.assertIsNone(self.pair("yarn run e2e", "yarn e2e"))
        self.assertIsNone(self.pair("pnpm exec e2e", "make exec"))  # `exec` isn't a task name
        self.assertIsNone(self.pair("make e2e", "make e2e"))

    def test_a_tracked_edit_in_between_cancels(self):
        failures.record_failure(self.paths, self.g, "s", "npm run e2e", "Exit code 1\nError: it failed")
        failures.note_edit(self.paths, self.g, "s", "src/app.js")
        self.assertIsNone(failures.take_pair(self.paths, self.g, "s", "make e2e"))

    def test_proposal_checks_the_failing_runner_only(self):
        from sayonce import match
        failures.record_failure(self.paths, self.g, "s", "npm run e2e", "Exit code 1\nError: it failed")
        line = failures.proposal(failures.take_pair(self.paths, self.g, "s", "make e2e"), [])
        self.assertIn('--check-command "npm run e2e" --instead "run make e2e"', line)
        self.assertFalse(match.command_match("npm run e2e", "make e2e"))
