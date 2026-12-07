"""Phase 9c: what happened to which rules in a session, and `sayonce why`."""
import json
import os
import shutil
import subprocess

from helpers import ProjectCase, canaries, clean_env
from sayonce import hooks, state, store
from sayonce.redact import Gate


class WhyTest(ProjectCase):
    def setUp(self):
        super().setUp()
        self.git_init()
        self.write("legacy/import.js", "x\n")
        self.remember("Every handler in src/api validates its input with zod", "bad input crashed orders",
                      "--path", "src/api/**")                                                    # sy-1
        self.remember("Run the tests with make check, not npm test", "make starts the test database",
                      "--check-command", "npm test")                                            # sy-2
        self.remember("Migrations are reviewed by two people", "they lock tables", "--keyword", "migration")  # sy-3
        self.remember("Dates are ISO 8601 in every report", "a script parses them")              # sy-4
        self.remember("Never run the legacy importer", "it corrupts orders", "--check-command",
                      "node legacy/import.js", "--ends", "path_missing:legacy")                  # sy-5
        self.paths = store.Paths(self.root)

    def prompt(self, sid, text):
        self.hook("UserPromptSubmit", {"session_id": sid, "prompt": text})

    def pre(self, sid, tool, **tool_input):
        if "file_path" in tool_input:
            tool_input["file_path"] = os.path.join(self.root, tool_input["file_path"])
        return self.hook("PreToolUse", {"session_id": sid, "tool_name": tool, "tool_input": tool_input})[1]

    def why(self, sid=None, *args):
        env = clean_env(SAYONCE_SESSION_ID=sid) if sid else clean_env()
        return self.cli("why", *args, env=env)

    def events(self, sid):
        return state.load_session(self.paths, sid).get("events") or []

    def play(self, sid="s-1"):
        """Turn 1: an edit in src/api (paused), npm test (reminded); turn 2: a migration prompt
        (keyword), npm test again (blocked); turn 3: "anyway" (overridden)."""
        self.hook("SessionStart", {"session_id": sid, "source": "startup"})
        self.prompt(sid, "Add a getUser handler, then run the tests")
        self.pre(sid, "Write", file_path="src/api/users.js", content="x")
        key = [t for n, t, _ in canaries() if n == "assignment"][0]
        self.pre(sid, "Bash", command="%s npm test" % key)
        self.prompt(sid, "Now write a migration for orders")
        self.pre(sid, "Bash", command="npm test")
        self.prompt(sid, "Run npm test anyway")
        self.pre(sid, "Bash", command="npm test")

    def test_events_from_each_place(self):
        self.play()
        got = {(e["id"], e["what"]): e for e in self.events("s-1")}
        self.assertEqual(got[("sy-1", "paused")]["file"], "src/api/users.js")
        self.assertEqual(got[("sy-1", "paused")]["tool"], "Write")
        self.assertEqual((got[("sy-2", "reminded")]["turn"], got[("sy-2", "blocked")]["turn"],
                          got[("sy-2", "overridden")]["turn"]), (1, 2, 3))
        self.assertEqual(got[("sy-3", "keyword")]["turn"], 2)
        self.assertNotIn("file", got[("sy-2", "blocked")])

    def test_no_command_text_and_no_secret(self):
        self.play()
        raw = open(state.session_file(self.paths, "s-1")).read()
        events = json.dumps(self.events("s-1"))
        self.assertNotIn("npm test", events)
        out = self.why("s-1")
        for _, _, fragment in canaries():
            self.assertNotIn(fragment, raw)
            self.assertNotIn(fragment, out.stdout)
        self.assertNotIn("plainvalue123", self.why("s-1", "--json").stdout)

    def test_report_text(self):
        self.play()
        out = self.why("s-1")
        self.assertEqual(out.returncode, 0, out.stderr)
        text = out.stdout
        self.assertIn("sayonce: project rules in this session", text)
        held, shown = text.index("Held to:"), text.index("Shown:")
        self.assertLess(held, shown)
        self.assertIn('- sy-2 "Run the tests with make check, not npm test": always on (in context all session), '
                      'reminded once (turn 1), '
                      'blocked once (turn 2), let through by the user\'s override once (turn 3). '
                      'Why: make starts the test database. (Dana, ', text)
        self.assertIn('- sy-1 "Every handler in src/api validates its input with zod": shown before editing '
                      'src/api/users.js (turn 1). Why: bad input crashed orders.', text)
        self.assertIn("- sy-3 \"Migrations are reviewed by two people\": shown with a prompt that named its keyword (turn 2).", text)
        self.assertNotIn("sy-4", text)
        self.assertIn("Always in context: 2 other rules that apply everywhere (`sayonce list`).", text)

    def test_loaded_and_corrected(self):
        self.hook("SessionStart", {"session_id": "s-1", "source": "startup"})
        folder = os.path.join(self.root, ".claude", "rules", "sayonce")
        rendered = os.path.join(folder, [n for n in os.listdir(folder) if n.startswith("src-api")][0])
        self.hook("InstructionsLoaded", {"session_id": "s-1", "file_path": rendered, "load_reason": "path_glob_match"})
        self.pre("s-1", "Bash", command="npm test")
        self.prompt("s-1", "I told you to run make check, not npm test")
        whats = {(e["id"], e["what"]) for e in self.events("s-1")}
        self.assertIn(("sy-1", "loaded"), whats)
        self.assertIn(("sy-2", "corrected"), whats)
        self.assertIn("counted as broken when the user said so once", self.why("s-1").stdout)

    def test_always_on_rule_is_not_described_by_turn(self):
        rendered = os.path.join(self.root, ".claude", "rules", "sayonce.md")
        for turn, text in enumerate(("", "Run the tests", "Run npm test anyway")):
            if turn == 0:
                self.hook("SessionStart", {"session_id": "s-1", "source": "startup"})
            else:
                self.prompt("s-1", text)
            # Claude Code loads the always-on file again at each start, resume or compaction.
            self.hook("InstructionsLoaded", {"session_id": "s-1", "file_path": rendered, "load_reason": "session_start"})
            if turn:
                self.pre("s-1", "Bash", command="npm test")
        self.assertIn(("sy-2", "loaded"), {(e["id"], e["what"]) for e in self.events("s-1")})
        text = self.why("s-1").stdout
        line = [l for l in text.splitlines() if l.startswith("- sy-2 ")][0]
        self.assertIn(": always on (in context all session), ", line)
        self.assertNotIn("loaded", line)
        self.assertNotIn("turns 0", line)
        self.assertIn("let through by the user's override once (turn 2)", line)
        item = [i for i in json.loads(self.why("s-1", "--json").stdout)["held_to"] if i["id"] == "sy-2"][0]
        self.assertTrue(item["always_on"])
        self.assertNotIn("loaded", [e["what"] for e in item["events"]])

    def test_always_on_rule_only_loaded_is_shown(self):
        self.hook("SessionStart", {"session_id": "s-1", "source": "startup"})
        rendered = os.path.join(self.root, ".claude", "rules", "sayonce.md")
        self.hook("InstructionsLoaded", {"session_id": "s-1", "file_path": rendered, "load_reason": "session_start"})
        text = self.why("s-1").stdout
        self.assertIn('- sy-4 "Dates are ISO 8601 in every report": always on (in context all session). Why:', text)
        self.assertLess(text.index("Shown:"), text.index("- sy-4 "))

    def test_scoped_rule_still_loaded_with_a_matching_file(self):
        self.hook("SessionStart", {"session_id": "s-1", "source": "startup"})
        folder = os.path.join(self.root, ".claude", "rules", "sayonce")
        rendered = os.path.join(folder, [n for n in os.listdir(folder) if n.startswith("src-api")][0])
        self.hook("InstructionsLoaded", {"session_id": "s-1", "file_path": rendered, "load_reason": "path_glob_match"})
        line = [l for l in self.why("s-1").stdout.splitlines() if l.startswith("- sy-1 ")][0]
        self.assertIn(": loaded with a matching file (turn 0).", line)
        self.assertNotIn("always on", line)

    def test_ended_three_ways(self):
        self.hook("SessionStart", {"session_id": "s-1", "source": "startup"})
        shutil.rmtree(os.path.join(self.root, "legacy"))
        self.pre("s-1", "Bash", command="node legacy/import.js")          # the ladder's re-check
        self.cli("end", "sy-4", "--because", "reports moved to the data team",
                 env=clean_env(SAYONCE_SESSION_ID="s-1"))                  # by hand
        report = json.loads(self.why("s-1", "--json").stdout)
        self.assertEqual([i["id"] for i in report["ended"]], ["sy-4", "sy-5"])
        text = self.why("s-1").stdout
        self.assertIn("Ended because: reports moved to the data team.", text)
        self.assertIn('- sy-5 "Never run the legacy importer": ended at the start of the session. '
                      'Ended because: legacy no longer exists.', text)
        self.assertIn("Always in context: 1 other rule that applies everywhere", text)
        self.assertNotIn("always on", text)  # an ended rule wasn't in context all session

    def test_ended_at_session_start(self):
        shutil.rmtree(os.path.join(self.root, "legacy"))
        self.hook("SessionStart", {"session_id": "s-1", "source": "startup"})
        self.assertIn(("sy-5", "ended"), {(e["id"], e["what"]) for e in self.events("s-1")})

    def test_session_only_rules_are_listed(self):
        self.hook("SessionStart", {"session_id": "s-1", "source": "startup"})
        self.cli("remember", "--session", "--text", "Skip the slow tests today", "--why", "demo in an hour",
                 env=clean_env(SAYONCE_SESSION_ID="s-1"))
        text = self.why("s-1").stdout
        self.assertIn("This session only:\n- sp-1 \"Skip the slow tests today\" Why: demo in an hour.", text)

    def test_once_per_rule_kind_and_turn_and_capped(self):
        g = Gate(None, {})
        state.touch_session(self.paths, "s-1", g)
        state.note_event(self.paths, "s-1", g, ["sy-1"], "paused", "Write", "a.js")
        state.note_event(self.paths, "s-1", g, ["sy-1"], "paused", "Write", "b.js")
        self.assertEqual(len(self.events("s-1")), 1)
        for i in range(state.EVENTS_MAX + 20):
            state.note_event(self.paths, "s-1", g, ["sy-%d" % (i + 10)], "keyword")
        events = self.events("s-1")
        self.assertEqual(len(events), state.EVENTS_MAX)
        self.assertEqual(events[-1]["id"], "sy-%d" % (state.EVENTS_MAX + 29))
        state.note_event(self.paths, "s-1", g, ["sy-1"], "magic")        # unknown kinds are ignored
        self.assertEqual(len(self.events("s-1")), state.EVENTS_MAX)

    def test_resume_keeps_the_events(self):
        self.play()
        self.hook("SessionStart", {"session_id": "s-1", "source": "resume"})
        self.hook("SessionStart", {"session_id": "s-1", "source": "compact"})
        self.assertIn("Held to:", self.why("s-1").stdout)

    def test_previous_and_other_sessions(self):
        self.play("s-1")
        path = state.session_file(self.paths, "s-1")
        data = json.load(open(path))
        data["started"] = "2026-12-01T09:00:00Z"
        with open(path, "w") as f:
            json.dump(data, f)
        self.hook("SessionStart", {"session_id": "s-2", "source": "startup"})
        empty = self.why("s-2")
        self.assertIn("sayonce: no project rules came up in this session", empty.stdout)
        prev = self.why("s-2", "--previous")
        self.assertIn("sayonce: project rules in your previous session (started 2026-12-01 09:00)", prev.stdout)
        self.assertIn("sy-2", prev.stdout)
        self.assertIn("sy-2", self.why("s-2", "--session", "s-1").stdout)
        self.assertIn("no record of session nope", self.why("s-2", "--session", "nope").stdout)
        self.assertEqual(self.why("s-2", "--session", "s-1", "--previous").returncode, 2)

    def test_no_session(self):
        out = self.why()
        self.assertEqual(out.returncode, 2)
        self.assertIn("--previous", out.stderr)
        self.assertEqual(self.why(None, "--previous").returncode, 2)   # no records at all

    def test_plain_call(self):
        for cmd in ("sayonce why", "sayonce why --previous", "sayonce why --session abc --json"):
            self.assertTrue(hooks.is_plain_cli_call(cmd, "/nowhere/sayonce"), cmd)


class ResumeOrphanTest(ProjectCase):
    """On --resume, Claude Code fires InstructionsLoaded under a temporary session id first. The
    record it leaves must not become `--previous`, is deleted at a later session start, and the
    id exported for Bash is the real one."""

    def setUp(self):
        super().setUp()
        self.git_init()
        self.remember("Run the tests with make check, not npm test", "make starts the test database",
                      "--check-command", "npm test")                                         # sy-1, always-on
        self.paths = store.Paths(self.root)
        self.rendered = os.path.join(self.root, ".claude", "rules", "sayonce.md")

    def loaded(self, sid):
        self.hook("InstructionsLoaded", {"session_id": sid, "file_path": self.rendered,
                                         "load_reason": "session_start"})

    def worked_session(self, sid, started):
        self.hook("SessionStart", {"session_id": sid, "source": "startup"})
        self.hook("UserPromptSubmit", {"session_id": sid, "prompt": "Run npm test."})
        self.hook("PreToolUse", {"session_id": sid, "tool_name": "Bash", "tool_input": {"command": "npm test"}})
        path = state.session_file(self.paths, sid)
        data = json.load(open(path))
        data["started"] = started
        with open(path, "w") as f:
            json.dump(data, f)

    def age(self, sid, seconds):
        path = state.session_file(self.paths, sid)
        os.utime(path, (os.path.getmtime(path) - seconds,) * 2)

    def test_previous_skips_records_that_never_had_a_turn(self):
        self.worked_session("s-1", "2026-12-01T09:00:00Z")
        self.loaded("temp-1")                                     # the orphan: started later than s-1
        self.assertTrue(os.path.exists(state.session_file(self.paths, "temp-1")))
        self.assertEqual(state.previous_session(self.paths, "s-2"), "s-1")
        out = self.cli("why", "--previous", env=clean_env(SAYONCE_SESSION_ID="s-2"))
        self.assertIn("your previous session (started 2026-12-01 09:00)", out.stdout)
        self.assertIn("sy-1", out.stdout)

    def test_empty_records_deleted_at_session_start(self):
        self.worked_session("s-1", "2026-12-01T09:00:00Z")
        self.loaded("temp-old")
        self.age("temp-old", 120)
        self.loaded("temp-new")                                   # under a minute: maybe starting now
        self.loaded("s-2")                                        # the starting session's own record
        self.age("s-2", 120)
        self.hook("SessionStart", {"session_id": "s-2", "source": "startup"})
        self.assertFalse(os.path.exists(state.session_file(self.paths, "temp-old")))
        self.assertTrue(os.path.exists(state.session_file(self.paths, "temp-new")))
        self.assertTrue(os.path.exists(state.session_file(self.paths, "s-2")))
        self.assertTrue(os.path.exists(state.session_file(self.paths, "s-1")))   # had turns: kept
        self.assertEqual(json.load(open(state.session_file(self.paths, "s-2")))["source"], "startup")

    def test_session_only_rule_record_kept(self):
        self.cli("remember", "--session", "--text", "Skip the slow tests", "--why", "quick pass",
                 env=clean_env(SAYONCE_SESSION_ID="s-9"))
        self.age("s-9", 120)
        self.hook("SessionStart", {"session_id": "s-2", "source": "startup"})
        self.assertTrue(os.path.exists(state.session_file(self.paths, "s-9")))

    def test_the_real_id_wins_on_resume(self):
        """The probe (2026-12-07) found Bash sees the real id after --resume; this pins it: only
        SessionStart exports the id, and it runs under the real one."""
        env_file = os.path.join(self.tmp, "env.sh")
        env = clean_env(CLAUDE_PROJECT_DIR=self.root, CLAUDE_ENV_FILE=env_file)
        self.worked_session("real-1", "2026-12-01T09:00:00Z")
        open(env_file, "w").close()
        self.hook("InstructionsLoaded", {"session_id": "temp-1", "file_path": self.rendered,
                                         "load_reason": "session_start"}, env=env)
        self.hook("SessionStart", {"session_id": "real-1", "source": "resume"}, env=env)
        exported = open(env_file).read()
        self.assertNotIn("temp-1", exported)
        self.assertIn("export SAYONCE_SESSION_ID=real-1", exported)
        got = subprocess.run(["bash", "-c", ". %s; echo $SAYONCE_SESSION_ID" % env_file],
                             capture_output=True, text=True).stdout.strip()
        self.assertEqual(got, "real-1")
        out = self.cli("why", env=clean_env(SAYONCE_SESSION_ID=got))
        self.assertIn("sy-1", out.stdout)                         # the resumed session's own record
