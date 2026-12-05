"""Every canary through every Phase 1 write path leaves no trace in anything sayonce keeps."""
import os

from helpers import CHECK_RE, ProjectCase, canaries, clean_env


class SecretsEndToEndTest(ProjectCase):
    def assert_no_trace(self, fragments, extra_text=""):
        kept = self.all_kept_text() + extra_text
        for fragment in fragments:
            self.assertNotIn(fragment, kept)
        self.assertIsNone(CHECK_RE.search(kept), CHECK_RE.search(kept) and CHECK_RE.search(kept).group(0)[:12])

    def test_every_canary_in_every_field(self):
        self.git_init()
        outputs = []
        for name, text, _ in canaries():
            for field in ("--text", "--why", "--quote", "--instead", "--anchor", "--who", "--ends-text"):
                args = {"--text": "Deploy with care", "--why": "the release script is fragile"}
                value = "remember %s when deploying the api" % text
                args[field] = value
                argv = ["remember", "--distinct"]
                for k, v in args.items():
                    argv += [k, v]
                if field == "--ends-text":
                    argv += ["--ends", "manual"]
                out = self.cli(*argv)
                allowed = (0, 2, 4) if field == "--anchor" else (0, 4)  # anchors must be existing paths
                self.assertIn(out.returncode, allowed, (name, field, out.stderr))
                outputs.append(out.stdout + out.stderr)
        self.hook("SessionStart", {"session_id": "s-1", "source": "startup"})
        self.assert_no_trace([c[2] for c in canaries()], "\n".join(outputs))

    def test_env_file_and_environment_values(self):
        self.write(".env", "DB_PASSWORD=correcthorsebattery\nNODE_ENV=development\n")
        env = clean_env(SAYONCE_ROOT=self.root, MY_SERVICE_TOKEN="envcanary-value-7781")
        out = self.cli("remember", "--text", "Connect with password correcthorsebattery to the db",
                       "--why", "the token envcanary-value-7781 is only for ci", env=env)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assert_no_trace(["correcthorsebattery", "envcanary-value-7781"], out.stdout)
        self.assertIn("development", self.cli("remember", "--text", "Use the development db",
                                               "--why", "shared one is slow", env=env).stdout)

    def test_errors_log_holds_no_input(self):
        token = canaries()[0][1]
        from helpers import BIN
        import subprocess
        import sys
        subprocess.run([sys.executable, BIN, "hook", "SessionStart"], input='{"session_id": 5, "x": "%s"' % token,
                       env=clean_env(CLAUDE_PROJECT_DIR=self.root), capture_output=True, text=True)
        self.assert_no_trace([canaries()[0][2]])

    def test_phase_2_paths(self):
        import json
        canary_text, fragment = canaries()[0][1], canaries()[0][2]
        self.hook("UserPromptSubmit", {"session_id": "s-1",
                                       "prompt": "From now on use the key %s for deploys" % canary_text})
        self.remember("Use pnpm, not npm", "lockfile")
        out = self.cli("remember", "--text", "Use bun, not pnpm", "--why", "installs are much faster and the team agreed, see %s" % canary_text,
                       "--supersedes", "sy-1", "--quote", "we are switching the whole repository over to bun now %s" % canary_text)
        self.cli("remember", "--text", "Use bun, not npm, everywhere", "--why", "one tool for every package in the repository %s" % canary_text,
                 "--merge", "sy-2", "--quote", "please merge these two rules into a single one %s" % canary_text)
        self.assertEqual(out.returncode, 0, out.stderr)
        merged = self.cli("remember", "--text", "Use bun, not npm, everywhere", "--why", "x" * 5,
                          "--merge", "sy-2")
        self.hook("PostToolUse", {"session_id": "s-1", "tool_name": "Bash",
                                  "tool_response": {"stdout": merged.stdout + "\n" + canary_text}})
        self.assert_no_trace([fragment])
        self.assertEqual(json.loads(self.read(".claude/sayonce/local/sessions/s-1.json"))["turn"]["recorded"], ["sy-2"])

    def test_phase_3_pause_keeps_nothing(self):
        canary_text, fragment = canaries()[0][1], canaries()[0][2]
        os.makedirs(os.path.join(self.root, "src"))
        self.cli("remember", "--text", "Deploy the src tree with the release script only, never %s" % canary_text,
                 "--why", "the release script signs the build and records it", "--path", "src")
        out, data = self.hook("PreToolUse", {"session_id": "s-1", "tool_name": "Write",
                                             "tool_input": {"file_path": os.path.join(self.root, "src/a.js")}})
        self.assertIsNotNone(data)
        self.assert_no_trace([fragment], out.stdout)

    def test_phase_4_paths(self):
        import subprocess
        canary_text, fragment = canaries()[0][1], canaries()[0][2]
        self.git_init()
        os.makedirs(os.path.join(self.root, "legacy"))
        self.cli("remember", "--text", "Do not edit the legacy importer at all", "--why", "it is being removed soon",
                 "--ends", "path_missing:legacy", "--ends-text", "the importer and %s are gone" % canary_text)
        self.cli("remember", "--text", "Keep the old flow", "--why", "for now", "--ends", "branch_merged:%s" % canary_text)
        self.cli("remember", "--text", "Keep it", "--why", "for now", "--anchor", canary_text)
        os.rmdir(os.path.join(self.root, "legacy"))
        out, data = self.hook("SessionStart", {"session_id": "s-1", "source": "startup"})
        check = self.cli("check")
        self.assert_no_trace([fragment], out.stdout + check.stdout + check.stderr)

    def test_phase_5_paths(self):
        canary_text, fragment = canaries()[0][1], canaries()[0][2]
        self.git_init()
        self.cli("remember", "--text", "Never run the deploy tool by hand at all", "--why", "it is fragile",
                 "--check-command", "deploy %s" % canary_text, "--distinct")
        self.cli("remember", "--text", "Never run npm test in this project", "--why", "make sets things up",
                 "--check-command", "npm test", "--block", "--distinct")
        self.cli("block", "sy-1", "--check-command", "deploy --key %s" % canary_text)
        outs = []
        for prompt in ("run it anyway with %s" % canary_text, "go"):
            self.hook("UserPromptSubmit", {"session_id": "s-1", "prompt": prompt})
            for command in ("npm test --token %s" % canary_text, "deploy --key %s" % canary_text):
                out, _ = self.hook("PreToolUse", {"session_id": "s-1", "tool_name": "Bash",
                                                  "tool_input": {"command": command}})
                outs.append(out.stdout)
        self.assert_no_trace([fragment], "\n".join(outs))

    def test_phase_6_failures(self):
        canary_text, fragment = canaries()[0][1], canaries()[0][2]
        self.git_init()
        outs = []
        for command, error in (("npm test --token %s" % canary_text, "Exit code 1\nerror: bad token %s" % canary_text),
                               ("deploy %s" % canary_text, "Exit code 1\n%s" % canary_text)):
            out, _ = self.hook("PostToolUseFailure", {"session_id": "s-1", "tool_name": "Bash",
                                                      "tool_input": {"command": command}, "error": error})
            outs.append(out.stdout)
        for command in ("pnpm test --token %s" % canary_text, "npx deploy %s" % canary_text):
            out, _ = self.hook("PostToolUse", {"session_id": "s-1", "tool_name": "Bash",
                                               "tool_input": {"command": command}, "tool_response": {"stdout": ""}})
            outs.append(out.stdout)
        self.assert_no_trace([fragment], "\n".join(outs))

    def test_phase_7a_paths(self):
        canary_text, fragment = canaries()[0][1], canaries()[0][2]
        self.git_init()
        outs = []
        env = clean_env(SAYONCE_SESSION_ID="s-1")
        for args in (("remember", "--session", "--text", "Use the key %s today" % canary_text, "--why", "testing"),
                     ("remember", "--text", "Never commit the deploy key at all", "--why", "it leaks",
                      "--check-content", canary_text)):
            outs.append(self.cli(*args, env=env).stdout)
        for prompt in ("I told you not to use %s" % canary_text, "for this session use %s" % canary_text):
            outs.append(self.hook("UserPromptSubmit", {"session_id": "s-1", "prompt": prompt})[0].stdout)
        outs.append(self.hook("PostToolUse", {"session_id": "s-1", "tool_name": "Bash",
                                              "tool_input": {"command": "deploy %s 2>&1 | tail" % canary_text},
                                              "tool_response": {"stdout": "sh: deploy: command not found %s\n" % canary_text}})[0].stdout)
        outs.append(self.hook("Stop", {"session_id": "s-1"})[0].stdout)
        self.assert_no_trace([fragment], "\n".join(outs))

    def test_phase_7b_paths(self):
        import subprocess
        outs = []
        for i, (name, canary_text, fragment) in enumerate(canaries()[:6]):
            with self.subTest(name):
                self.tearDown(); self.setUp()
                self.git_init()
                secret = canary_text.replace("\n", " ")
                self.write("cfg/%d.json" % i, "{}\n")
                self.write("CLAUDE.md", "- Use npm for installs here, token %s ok.\n- Config is in `cfg/%d.json` %s.\n"
                           % (secret, i, secret))
                subprocess.run(["git", "add", "-A"], cwd=self.root, check=True)
                subprocess.run(["git", "commit", "-qm", "i"], cwd=self.root, check=True)
                subprocess.run(["git", "rm", "-q", "cfg/%d.json" % i], cwd=self.root, check=True)
                subprocess.run(["git", "commit", "-qm", "rm"], cwd=self.root, check=True)
                outs = [self.cli("remember", "--text", "Use pnpm for installs here, not npm", "--why", "lockfile").stdout,
                        self.cli("review").stdout, self.cli("review", "--json").stdout,
                        self.hook("SessionStart", {"session_id": "s", "source": "startup", "cwd": self.root})[0].stdout]
                self.remember("Use pnpm for installs here, not npm", "lockfile", "--distinct")
                self.cli("undo")
                self.assertIn(fragment, self.read("CLAUDE.md"))  # the user's file is never changed
                kept = self.all_kept_text()
                self.assert_no_trace([fragment], "\n".join(outs) + kept)
