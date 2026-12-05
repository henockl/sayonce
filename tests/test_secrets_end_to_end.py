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
                argv = ["remember"]
                for k, v in args.items():
                    argv += [k, v]
                if field == "--ends-text":
                    argv += ["--ends", "manual"]
                out = self.cli(*argv)
                self.assertIn(out.returncode, (0, 4), (name, field, out.stderr))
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
