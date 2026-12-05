"""Shared test helpers: throwaway projects, running the CLI and hooks, canaries.

Canaries are assembled from pieces at run time so ./check never sees a complete
secret-shaped string in this repository.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SOLUTION = os.path.join(REPO, "solution")
BIN = os.path.join(SOLUTION, "bin", "sayonce")
sys.path.insert(0, SOLUTION)


def clean_env(**extra):
    """The test process environment without any SAYONCE_* or CLAUDE* variable."""
    env = {k: v for k, v in os.environ.items()
           if not (k.startswith("SAYONCE_") or k.startswith("CLAUDE"))}
    env.update(extra)
    return env


def canaries():
    """(name, text to embed, fragment that must never be kept)."""
    pem_body = "MIIEow" + "IBAAKCAQEA" + "q9Xz"
    return [
        ("anthropic", "sk-" + "ant-" + "api03-" + "Zq8Wv" * 6, "Zq8Wv" * 6),
        ("openai", "sk-" + "proj" + "Ab3dE6gH9jK2mN5pQ8sT", "Ab3dE6gH9jK2mN5pQ8sT"),
        ("github", "gh" + "p_" + "A1b2C3d4E5" * 4, "A1b2C3d4E5" * 4),
        ("github_pat", "github_" + "pat_" + "11ABCDEFG0" * 4, "11ABCDEFG0" * 4),
        ("npm", "np" + "m_" + "a1B2c3D4e5" * 4, "a1B2c3D4e5" * 4),
        ("aws", "AK" + "IA" + "QWERTYUIOPASDFGH", "QWERTYUIOPASDFGH"),
        ("slack", "xo" + "xb-" + "123456789012-abcdefghij", "123456789012-abcdefghij"),
        ("private_key", "-----" + "BEGIN RSA PRIVATE KEY-----\n" + pem_body + "\n-----" +
         "END RSA PRIVATE KEY-----", pem_body),
        ("url_creds", "postgres://admin" + ":" + "hunter2pass" + "@db.example.com/app", "hunter2pass"),
        ("bearer", "Bear" + "er " + "eyJhbGciOiJIUzI1NiJ9" + "abcdefgh", "eyJhbGciOiJIUzI1NiJ9abcdefgh"),
        ("auth_header", "Authorization" + ": Basic " + "dXNlcjpwYXNzd29yZA==", "dXNlcjpwYXNzd29yZA"),
        ("assignment", "API_KEY" + "=" + "plainvalue123", "plainvalue123"),
        ("entropy", "Q7v9Lm2Kp4" + "Rt8Zx1Wb6N" + "c3Hd5Fg0Js2A", "Q7v9Lm2Kp4Rt8Zx1Wb6Nc3Hd5Fg0Js2A"),
    ]


# The secret regex from ./check, translated to Python.
CHECK_RE = re.compile(
    r"sk-(ant-)?[A-Za-z0-9_-]{20,}|(ghp|gho|ghs|ghu|ghr)_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}"
    r"|npm_[A-Za-z0-9]{30,}|AKIA[0-9A-Z]{16}|xox[abprs]-[A-Za-z0-9-]{10,}"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----|[a-z][a-z0-9+.-]*://[^/\s:@]+:[^/\s@]+@"
    r"|[Bb]earer [A-Za-z0-9._~+/-]{20,}")


class ProjectCase(unittest.TestCase):
    """A fresh project folder per test."""

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="sayonce-test-"))
        self.root = os.path.join(self.tmp, "proj")
        os.makedirs(self.root)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    # -- setup helpers
    def git_init(self, name="Dana", folder=None):
        folder = folder or self.root
        for args in (["init", "-q"], ["config", "user.name", name],
                     ["config", "user.email", "dana@example.invalid"]):
            subprocess.run(["git"] + args, cwd=folder, check=True, capture_output=True)

    def write(self, rel, text):
        path = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)
        return path

    def read(self, rel):
        with open(os.path.join(self.root, rel)) as f:
            return f.read()

    def exists(self, rel):
        return os.path.exists(os.path.join(self.root, rel))

    # -- running sayonce
    def cli(self, *args, cwd=None, env=None):
        return subprocess.run([sys.executable, BIN] + list(args), cwd=cwd or self.root,
                              env=env if env is not None else clean_env(),
                              capture_output=True, text=True)

    def remember(self, text="Use pnpm, not npm", why="the lockfile is pnpm's", *extra, **kw):
        out = self.cli("remember", "--text", text, "--why", why, *extra, **kw)
        self.assertEqual(out.returncode, 0, out.stderr)
        return out

    def hook(self, event, data, env=None):
        env = env if env is not None else clean_env(CLAUDE_PROJECT_DIR=self.root)
        out = subprocess.run([sys.executable, BIN, "hook", event], input=json.dumps(data),
                             env=env, capture_output=True, text=True, cwd=self.root)
        parsed = json.loads(out.stdout) if out.stdout.strip() else None
        return out, parsed

    # -- inspecting
    def all_kept_text(self):
        """Every file under .claude/, concatenated."""
        chunks = []
        base = os.path.join(self.root, ".claude")
        for folder, _, files in os.walk(base):
            for name in files:
                with open(os.path.join(folder, name), errors="replace") as f:
                    chunks.append(f.read())
        return "\n".join(chunks)
