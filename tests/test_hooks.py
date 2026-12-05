import json
import os
import subprocess

from helpers import ProjectCase, clean_env
from sayonce import MAX_INJECT_CHARS


class SessionStartTest(ProjectCase):
    def start(self, env_file=None, sid="sess-1", source="startup", root=None):
        root = root or self.root
        extra = {"CLAUDE_PROJECT_DIR": root}
        if env_file:
            extra["CLAUDE_ENV_FILE"] = env_file
        return self.hook("SessionStart", {"session_id": sid, "source": source, "cwd": root},
                         env=clean_env(**extra))

    def test_output_shape_and_size(self):
        self.remember()
        out, data = self.start()
        self.assertEqual(out.returncode, 0)
        self.assertEqual(data["systemMessage"], "sayonce: 1 rule kept")
        ctx = data["hookSpecificOutput"]["additionalContext"]
        self.assertEqual(data["hookSpecificOutput"]["hookEventName"], "SessionStart")
        self.assertLessEqual(len(ctx), MAX_INJECT_CHARS)
        self.assertIn("change only through the CLI", ctx)
        self.assertIn("don't need to be opened", ctx)
        self.assertIn("bin/sayonce", ctx)

    def test_creates_store_and_session_state(self):
        self.start()
        self.assertTrue(self.exists(".claude/sayonce/rules"))
        self.assertEqual(self.read(".claude/sayonce/local/.gitignore"), "*\n")
        self.assertTrue(self.exists(".claude/sayonce/local/sessions/sess-1.json"))

    def test_env_file_exports_session_and_root(self):
        spaced = os.path.join(self.tmp, "my project")
        os.makedirs(spaced)
        env_file = os.path.join(self.tmp, "env.sh")
        self.start(env_file=env_file, root=spaced)
        out = subprocess.run(["bash", "-c", 'source "$1"; printf "%s|%s" "$SAYONCE_SESSION_ID" "$SAYONCE_ROOT"',
                              "_", env_file], capture_output=True, text=True)
        self.assertEqual(out.stdout, "sess-1|%s" % os.path.realpath(spaced))

    def test_no_env_file_when_unset(self):
        out, data = self.start(env_file=None)
        self.assertIsNotNone(data)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "env.sh")))

    def test_rebuilds_renders_from_the_ledger(self):
        self.remember()
        os.unlink(os.path.join(self.root, ".claude/rules/sayonce.md"))
        self.start()
        self.assertIn("Use pnpm", self.read(".claude/rules/sayonce.md"))

    def test_broken_input_exits_quietly(self):
        from helpers import BIN
        import sys
        p = subprocess.run([sys.executable, BIN, "hook", "SessionStart"], input="{not json",
                           env=clean_env(CLAUDE_PROJECT_DIR=self.root), capture_output=True, text=True)
        self.assertEqual((p.returncode, p.stdout), (0, ""))
        p = subprocess.run([sys.executable, BIN, "hook", "NoSuchEvent"], input="{}",
                           env=clean_env(CLAUDE_PROJECT_DIR=self.root), capture_output=True, text=True)
        self.assertEqual((p.returncode, p.stdout), (0, ""))


class GuardTest(ProjectCase):
    PROTECTED = [".claude/sayonce/rules/sy-1.json", ".claude/sayonce/local/sessions/x.json",
                 ".claude/rules/sayonce.md", ".claude/rules/sayonce/src-api.md",
                 ".Claude/Rules/Sayonce.md"]
    ALLOWED = ["src/app.py", "CLAUDE.md", ".claude/rules/other.md", ".claude/settings.json",
               ".claude/rules/sayonce-notes.md"]

    def pre(self, tool, rel, key="file_path"):
        target = os.path.join(self.root, rel)
        return self.hook("PreToolUse", {"tool_name": tool, "tool_input": {key: target}})

    def test_denies_protected_paths_for_each_tool(self):
        for tool, key in (("Edit", "file_path"), ("Write", "file_path"), ("NotebookEdit", "notebook_path")):
            for rel in self.PROTECTED:
                out, data = self.pre(tool, rel, key)
                self.assertEqual(out.returncode, 0)
                self.assertIsNotNone(data, (tool, rel))
                hso = data["hookSpecificOutput"]
                self.assertEqual(hso["permissionDecision"], "deny")
                self.assertIn("sayonce remember", hso["permissionDecisionReason"])

    def test_silent_for_other_paths_and_tools(self):
        for rel in self.ALLOWED:
            out, data = self.pre("Edit", rel)
            self.assertIsNone(data, rel)
        out, data = self.pre("Read", ".claude/rules/sayonce.md")
        self.assertIsNone(data)
        out, data = self.hook("PreToolUse", {"tool_name": "Edit",
                                             "tool_input": {"file_path": os.path.join(self.tmp, "x.md")}})
        self.assertIsNone(data)


class PromptTest(ProjectCase):
    def prompt(self, text, sid="s-1"):
        return self.hook("UserPromptSubmit", {"session_id": sid, "prompt": text})

    def test_nudge_on_decision(self):
        out, data = self.prompt("Fix the typo. Oh, and from now on we deploy from the release branch.")
        ctx = data["hookSpecificOutput"]["additionalContext"]
        self.assertIn("sayonce remember", ctx)
        self.assertLess(len(ctx), 400)
        turn = json.loads(self.read(".claude/sayonce/local/sessions/s-1.json"))["turn"]
        self.assertTrue(turn["flagged"])

    def test_silent_on_small_talk_but_turn_started(self):
        out, data = self.prompt("thanks, looks good")
        self.assertIsNone(data)
        turn = json.loads(self.read(".claude/sayonce/local/sessions/s-1.json"))["turn"]
        self.assertEqual((turn["flagged"], turn["recorded"]), (False, []))

    def test_prompt_text_never_stored(self):
        self.prompt("From now on use the zebracorn-unique-word deploy script.")
        self.assertNotIn("zebracorn", self.all_kept_text())


class BashAllowTest(ProjectCase):
    def pre(self, command):
        return self.hook("PreToolUse", {"tool_name": "Bash", "tool_input": {"command": command}})[1]

    def test_allowed(self):
        from helpers import BIN
        for command in ("sayonce list", 'sayonce remember --text "Use pnpm; not npm" --why "lockfile (pnpm)"',
                        "sayonce remember --text 'costs $5' --why x", "%s show sy-1" % BIN,
                        "python3 %s end sy-1 --because done" % BIN):
            data = self.pre(command)
            self.assertIsNotNone(data, command)
            self.assertEqual(data["hookSpecificOutput"]["permissionDecision"], "allow")

    def test_left_to_normal_approval(self):
        for command in ("sayonce list && rm -rf build", "sayonce list | cat", "sayonce list > out",
                        'sayonce remember --text "$(id)" --why x', "sayonce remember --text `id` --why x",
                        "X=1 sayonce list", "sayonce hook SessionStart", 'echo "sayonce list"',
                        "/usr/local/bin/other list", "sayonce", "sayonce list\nrm x", "ls"):
            self.assertIsNone(self.pre(command), command)


class MarkerScanTest(ProjectCase):
    def post(self, response, sid="hook-sess"):
        return self.hook("PostToolUse", {"session_id": sid, "tool_name": "Bash",
                                         "tool_input": {"command": "whatever"}, "tool_response": response})

    def turn(self, sid="hook-sess"):
        path = ".claude/sayonce/local/sessions/%s.json" % sid
        return json.loads(self.read(path))["turn"]["recorded"] if self.exists(path) else []

    def history(self, rid="sy-1"):
        return json.loads(self.cli("show", rid, "--json").stdout)["history"]

    def test_plain_json_and_odd_shapes(self):
        plain = self.remember().stdout
        js = self.cli("remember", "--text", "Two", "--why", "b", "--json").stdout
        self.post({"stdout": plain, "stderr": "", "interrupted": False})
        self.post({"stdout": "chained first\n" + js, "stderr": ""})
        self.assertEqual(self.turn(), ["sy-1", "sy-2"])

    def test_session_stamp_corrected(self):
        out = self.remember(env=clean_env(SAYONCE_ROOT=self.root, SAYONCE_SESSION_ID="env-sess"))
        self.assertEqual(self.history()[-1]["session"], "env-sess")
        self.post({"stdout": out.stdout})
        self.assertEqual(self.history()[-1]["session"], "hook-sess")
        self.remember("Second rule here", "because", "--distinct")
        self.post({"stdout": "sayonce: recorded sy-2"})
        self.assertEqual(self.history("sy-2")[-1]["session"], "hook-sess")

    def test_rejected_markers(self):
        self.remember()
        path = os.path.join(self.root, ".claude/sayonce/rules/sy-1.json")
        rec = json.load(open(path))
        rec["history"][-1]["at"] = "2026-01-01T00:00:00Z"
        with open(path, "w") as f:
            json.dump(rec, f)
        self.post({"stdout": "old log: sayonce: recorded sy-1\nsayonce: recorded sy-77\nsayonce: pending sp-1"})
        self.assertEqual(self.turn(), [])
        self.assertNotIn("session", self.history()[-1])

    def test_fast_path_and_other_tools(self):
        self.remember()
        out, data = self.post({"stdout": "nothing to see"})
        self.assertIsNone(data)
        self.hook("PostToolUse", {"session_id": "hook-sess", "tool_name": "Read",
                                  "tool_response": {"content": "sayonce: recorded sy-1"}})
        self.assertEqual(self.turn(), [])


class ScopedDeliveryTest(ProjectCase):
    def setUp(self):
        super().setUp()
        os.makedirs(os.path.join(self.root, "src", "api"))
        self.remember("Every handler validates its input with zod", "the API is public", "--path", "src/api")
        self.remember("Run the tests with make check, not npm test", "make sets up the env", "--command", "npm test")
        self.remember("Never push to main", "main is protected", "--command", "git push")
        self.remember("Write commit messages in English", "the team is international")

    def edit(self, rel, tool="Write", sid="s-1", key="file_path"):
        return self.hook("PreToolUse", {"session_id": sid, "tool_name": tool,
                                        "tool_input": {key: os.path.join(self.root, rel)}})[1]

    def bash(self, command, sid="s-1"):
        return self.hook("PreToolUse", {"session_id": sid, "tool_name": "Bash",
                                        "tool_input": {"command": command}})[1]

    def reason(self, data):
        self.assertIsNotNone(data)
        hso = data["hookSpecificOutput"]
        self.assertEqual(hso["permissionDecision"], "deny")
        return hso["permissionDecisionReason"]

    def test_edit_paused_once_per_rule_per_session(self):
        for tool, key in (("Write", "file_path"), ("Edit", "file_path"), ("NotebookEdit", "notebook_path")):
            sid = "s-" + tool
            reason = self.reason(self.edit("src/api/users.js", tool, sid, key))
            self.assertIn("before this edit", reason)
            self.assertIn("zod. Why: the API is public.", reason)
            self.assertIn("(sy-1)", reason)
            self.assertNotIn("violat", reason.lower())
            self.assertIsNone(self.edit("src/api/users.js", tool, sid, key))
            self.assertIsNone(self.edit("src/api/other.js", tool, sid, key))

    def test_no_pause_elsewhere_or_for_everywhere_rules(self):
        self.assertIsNone(self.edit("web/home.js"))
        self.assertIsNone(self.edit("README.md"))
        self.assertIsNone(self.bash("ls -la"))
        self.assertIsNone(self.hook("PreToolUse", {"session_id": "s-1", "tool_name": "Read",
                                                   "tool_input": {"file_path": os.path.join(self.root, "src/api/a.js")}})[1])

    def test_native_load_counts_as_shown(self):
        self.hook("InstructionsLoaded", {"session_id": "s-1", "load_reason": "path_glob_match",
                                         "file_path": os.path.join(self.root, ".claude/rules/sayonce/src-api.md")})
        self.assertIsNone(self.edit("src/api/users.js"))
        self.hook("InstructionsLoaded", {"session_id": "s-2", "file_path": os.path.join(self.root, "CLAUDE.md")})
        self.assertIsNotNone(self.edit("src/api/users.js", sid="s-2"))

    def test_chained_command_one_pause(self):
        reason = self.reason(self.bash("cd app && npm test && git push origin main"))
        self.assertIn("before this command", reason)
        self.assertIn("(sy-2)", reason)
        self.assertIn("(sy-3)", reason)
        self.assertNotIn("origin main", reason)  # the command is never quoted back
        self.assertIsNone(self.bash("cd app && npm test && git push origin main"))
        self.assertIsNone(self.bash("npm test"))

    def test_plain_sayonce_never_paused(self):
        self.remember("Prefer sayonce list over reading files", "the CLI is the interface", "--command", "sayonce *")
        data = self.bash("sayonce list")
        self.assertEqual(data["hookSpecificOutput"]["permissionDecision"], "allow")

    def test_guard_wins(self):
        self.remember("Rules in the store", "test", "--path", ".claude/sayonce/**", "--distinct")
        reason = self.reason(self.edit(".claude/sayonce/rules/sy-1.json"))
        self.assertIn("changes only through the sayonce CLI", reason)

    def test_compact_resets(self):
        self.reason(self.edit("src/api/users.js"))
        self.assertIsNone(self.edit("src/api/users.js"))
        self.hook("SessionStart", {"session_id": "s-1", "source": "compact"})
        self.reason(self.edit("src/api/users.js"))
        self.hook("SessionStart", {"session_id": "s-1", "source": "resume"})
        self.assertIsNone(self.edit("src/api/users.js"))

    def test_size_limit_keeps_the_rest_for_later(self):
        from sayonce import MAX_INJECT_CHARS
        for i in range(30):
            self.remember("Handler rule number %d about %s" % (i, "x" * 120), "reason %d" % i,
                          "--path", "src/api/**", "--distinct")
        reason = self.reason(self.edit("src/api/a.js"))
        self.assertLessEqual(len(reason), MAX_INJECT_CHARS)
        second = self.reason(self.edit("src/api/a.js"))
        self.assertNotEqual(reason, second)

    def test_no_session_id_no_pause(self):
        out, data = self.hook("PreToolUse", {"tool_name": "Write",
                                             "tool_input": {"file_path": os.path.join(self.root, "src/api/x.js")}})
        self.assertIsNone(data)


class EndAndStaleAtStartTest(ProjectCase):
    def setUp(self):
        super().setUp()
        self.git_init()
        self.g("checkout", "-q", "-b", "main")
        self.write("pages/checkout/index.js", "x")
        self.write("src/api/v1/h.js", "x")
        self.g("add", "-A")
        self.g("commit", "-q", "-m", "init")
        self.g("checkout", "-q", "-b", "redesign")
        self.write("pages/checkout/new.js", "y")
        self.g("add", "-A")
        self.g("commit", "-q", "-m", "redesign")
        self.g("checkout", "-q", "main")

    def g(self, *args):
        out = subprocess.run(["git"] + list(args), cwd=self.root, capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)

    def start(self, sid="s-1"):
        out, data = self.hook("SessionStart", {"session_id": sid, "source": "startup"})
        return data["systemMessage"], data["hookSpecificOutput"]["additionalContext"]

    def test_merge_ends_rule_once(self):
        self.remember("Leave pages/checkout alone", "the redesign rewrites it", "--path", "pages/checkout",
                      "--ends", "branch_merged:redesign", "--ends-text", "the redesign is merged")
        msg, ctx = self.start()
        self.assertEqual(msg, "sayonce: 1 rule kept")
        self.assertNotIn("Since last session", ctx)
        self.g("merge", "-q", "--no-ff", "--no-edit", "redesign")
        msg, ctx = self.start("s-2")
        self.assertEqual(msg, "sayonce: 0 rules kept · ended: sy-1")
        self.assertIn('Ended: sy-1 "Leave pages/checkout alone": branch redesign was merged into main', ctx)
        self.assertFalse(self.exists(".claude/rules/sayonce"))
        self.assertTrue(self.exists(".claude/sayonce/archive/sy-1.json"))
        last = json.loads(self.read(".claude/sayonce/archive/sy-1.json"))["history"][-1]
        self.assertEqual((last["event"], last["by"], last["auto"]), ("ended", "sayonce", True))
        msg, ctx = self.start("s-3")
        self.assertNotIn("sy-1", msg + ctx)

    def test_stale_with_hint_then_restored(self):
        self.remember("Handlers log the request id", "support needs it", "--path", "src/api/v1/**")
        self.assertEqual(json.loads(self.cli("show", "sy-1", "--json").stdout)["anchors"], ["src/api/v1"])
        self.g("mv", "src/api/v1", "src/api/v2")
        self.g("commit", "-q", "-m", "rename")
        msg, ctx = self.start()
        self.assertIn("stale: sy-1", msg)
        self.assertIn("`src/api/v1`, which no longer exists (renamed to `src/api/v2` in", ctx)
        self.assertIn("(Flagged stale: src/api/v1 no longer exists.)", self.read(".claude/rules/sayonce/src-api-v1.md"))
        msg, ctx = self.start("s-2")
        self.assertIn("stale: sy-1", msg)  # repeats until a person resolves it
        self.g("mv", "src/api/v2", "src/api/v1")
        self.g("commit", "-q", "-m", "back")
        msg, ctx = self.start("s-3")
        self.assertIn("Restored: sy-1", ctx)
        self.assertNotIn("Flagged stale", self.read(".claude/rules/sayonce/src-api-v1.md"))

    def test_needs_person_and_manual(self):
        self.remember("Leave pages/checkout alone", "the redesign rewrites it", "--path", "pages/checkout",
                      "--ends", "branch_merged:redesign", "--ends-text", "the redesign is merged")
        self.remember("Payments are frozen", "an audit is running", "--ends", "manual",
                      "--ends-text", "the audit is done")
        self.g("merge", "-q", "--squash", "redesign")
        self.g("commit", "-q", "-m", "Redesign (#3)")
        self.g("branch", "-q", "-D", "redesign")
        msg, ctx = self.start()
        self.assertIn("to confirm: sy-1", msg)
        self.assertIn("Needs a person: sy-1", ctx)
        self.assertIn("it stays active until then", ctx)
        self.assertIn('Ended only by a person: sy-2 "Payments are frozen" (until the audit is done)', ctx)
        self.assertTrue(self.exists(".claude/sayonce/rules/sy-1.json"))

    def test_many_notices_fit_the_budget(self):
        from sayonce import MAX_INJECT_CHARS
        for i in range(40):
            self.remember("Frozen area number %d %s" % (i, "q" * 60), "audit %d" % i, "--ends", "manual",
                          "--ends-text", "the audit %d is done" % i, "--distinct")
        msg, ctx = self.start()
        self.assertLessEqual(len(ctx), MAX_INJECT_CHARS)
        self.assertIn("more: `sayonce check`", ctx)
        self.assertIn("Run each sayonce command on its own", ctx)

    def test_two_starts_end_once(self):
        self.remember("Leave pages/checkout alone", "the redesign rewrites it", "--path", "pages/checkout",
                      "--ends", "branch_merged:redesign")
        self.g("merge", "-q", "--no-ff", "--no-edit", "redesign")
        import sys
        from helpers import BIN
        procs = [subprocess.Popen([sys.executable, BIN, "hook", "SessionStart"], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, text=True, cwd=self.root,
                                  env=clean_env(CLAUDE_PROJECT_DIR=self.root)) for _ in range(3)]
        for i, p in enumerate(procs):
            p.communicate(json.dumps({"session_id": "c-%d" % i, "source": "startup"}))
        history = json.loads(self.read(".claude/sayonce/archive/sy-1.json"))["history"]
        self.assertEqual([h["event"] for h in history].count("ended"), 1)


class FailureHooksTest(ProjectCase):
    def setUp(self):
        super().setUp()
        self.git_init()
        self.write("src/a.py", "x = 1\n")
        subprocess.run(["git", "add", "-A"], cwd=self.root)
        subprocess.run(["git", "commit", "-q", "-m", "i"], cwd=self.root)

    def fail(self, command, error, sid="s-1"):
        return self.hook("PostToolUseFailure", {"session_id": sid, "tool_name": "Bash",
                                                "tool_input": {"command": command}, "error": error})[1]

    def ok(self, command, sid="s-1"):
        data = self.hook("PostToolUse", {"session_id": sid, "tool_name": "Bash", "tool_input": {"command": command},
                                         "tool_response": {"stdout": "fine", "stderr": "", "interrupted": False}})[1]
        return ((data or {}).get("hookSpecificOutput") or {}).get("additionalContext")

    def edit(self, rel, sid="s-1"):
        return self.hook("PreToolUse", {"session_id": sid, "tool_name": "Write",
                                        "tool_input": {"file_path": os.path.join(self.root, rel)}})[1]

    def test_pair_proposed_once(self):
        self.assertIsNone(self.fail("npm test", "Exit code 1\nsh: jest: command not found"))
        line = self.ok("pnpm test")
        self.assertIn("`npm test` failed (sh: jest: command not found) and `pnpm test` worked", line)
        self.assertIsNone(self.ok("pnpm test"))

    def test_ignored_failures(self):
        self.fail("sayonce list", "Exit code 2\nusage")
        self.fail("npm test", "sayonce: this command was not run: it is blocked by project rules.")
        self.assertIsNone(self.ok("pnpm test"))

    def test_tracked_edit_cancels_untracked_is_named(self):
        self.fail("pytest tests", "Exit code 1\nFAILED tests/test_a.py")
        self.edit("src/a.py")
        self.assertIsNone(self.ok("uv run pytest tests"))
        self.fail("npm run dev", "Exit code 1\nError: DATABASE_URL is missing")
        self.edit(".env")
        line = self.ok("npm run dev")
        self.assertIn("`.env`", line)
        self.assertIn("never copy its contents", line)

    def test_other_session_and_existing_lesson(self):
        self.fail("npm test", "Exit code 1\njest: not found", sid="a")
        self.assertIsNone(self.ok("pnpm test", sid="b"))
        self.remember("Use pnpm test, not npm test", "npm test fails here", "--kind", "learned",
                      "--command", "npm test", "--check-command", "npm test")
        self.assertIsNone(self.ok("pnpm test", sid="a"))

    def test_proposed_command_runs(self):
        self.fail("npm test", "Exit code 1\nsh: jest: command not found")
        line = self.ok("pnpm test")
        command = line.split("`sayonce remember", 1)[1].rsplit("`", 1)[0]
        import shlex
        out = self.cli("remember", *shlex.split(command))
        self.assertEqual(out.returncode, 0, out.stderr)
        rec = json.loads(self.cli("show", "sy-1", "--json").stdout)
        self.assertEqual((rec["kind"], rec["scope"]["commands"], rec["check"]["pattern"]),
                         ("learned", ["npm test"], "npm test"))


class GitRecheckTest(ProjectCase):
    def setUp(self):
        super().setUp()
        self.git_init()
        self.g("checkout", "-q", "-b", "main")
        self.write("a.txt", "a")
        self.g("add", "-A")
        self.g("commit", "-q", "-m", "init")
        self.g("checkout", "-q", "-b", "redesign")
        self.write("b.txt", "b")
        self.g("add", "-A")
        self.g("commit", "-q", "-m", "r")
        self.g("checkout", "-q", "main")
        self.remember("Leave checkout alone", "the redesign rewrites it", "--ends", "branch_merged:redesign")

    def g(self, *args):
        subprocess.run(["git"] + list(args), cwd=self.root, capture_output=True)

    def post(self, command):
        return self.hook("PostToolUse", {"session_id": "s-1", "tool_name": "Bash", "tool_input": {"command": command},
                                         "tool_response": {"stdout": ""}})[1]

    def test_merge_in_session_ends_rule(self):
        self.assertIsNone(self.post("ls"))
        self.g("merge", "-q", "--no-ff", "--no-edit", "redesign")
        self.assertIsNone(self.post("npm test"))  # not a git command: no re-check
        data = self.post("git merge --no-ff redesign")
        self.assertIn("sayonce: Ended: sy-1", data["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(data["systemMessage"], "sayonce: ended: sy-1")
        self.assertIsNone(self.post("git status && git checkout main"))  # announced once


class SecretAuditTest(ProjectCase):
    def test_masks_own_files_reports_user_files(self):
        from helpers import canaries
        name, text, fragment = canaries()[0]
        self.remember()
        path = os.path.join(self.root, ".claude/sayonce/rules/sy-1.json")
        rec = json.load(open(path))
        rec["why"] = "the key is %s" % text
        open(path, "w").write(json.dumps(rec))
        self.write("CLAUDE.md", "# Project\n\nDeploy key: %s\n" % text)
        out, data = self.hook("SessionStart", {"session_id": "s-1", "source": "startup"})
        self.assertIn("masked a secret in 1 kept file", data["systemMessage"])
        self.assertIn("possible secret in CLAUDE.md line 3", data["systemMessage"])
        self.assertNotIn(fragment, open(path).read())
        self.assertIn(fragment, self.read("CLAUDE.md"))  # the user's file is never changed
        self.assertNotIn(fragment, out.stdout)
        self.assertIn("masked a secret in .claude/sayonce/rules/sy-1.json", self.read(".claude/sayonce/local/errors.log"))
