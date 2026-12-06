"""The secret gate (approach section 4). Every write sayonce makes passes through here.

Three layers, applied in this order:
  1. known values: the literal values in the project's .env files and in secret-named
     environment variables, held in memory only;
  2. patterns: token shapes (at least everything ./check looks for), Authorization headers,
     URL credentials and secret-named assignments;
  3. high entropy: long random-looking strings.
A masked value becomes PLACEHOLDER. When masking removes most of a text, the write is refused.

Nothing here logs, prints or returns a secret value. Patterns are assembled from pieces so this
file does not itself look like it holds secrets.
"""
import math
import os
import re

from . import KNOWN_VALUE_MIN, PLACEHOLDER


class SecretRefused(Exception):
    """The content is (mostly) a secret: nothing is written."""


# ---------------------------------------------------------------- names that look secret

_SECRET_WORDS = {
    "KEY", "KEYS", "APIKEY", "ACCESSKEY", "SECRETKEY", "PRIVATEKEY", "TOKEN", "TOKENS",
    "AUTHTOKEN", "SECRET", "SECRETS", "PASSWORD", "PASSWORDS", "PASSWD", "PASS", "PAT",
    "CREDENTIAL", "CREDENTIALS", "CREDS", "AUTH", "SIGNATURE", "SALT", "PASSPHRASE", "DSN",
    "COOKIE", "SESSIONKEY", "WEBHOOK",
}


def name_looks_secret(name):
    """True for names such as API_KEY, dbPassword, GITHUB_TOKEN, client-secret."""
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name)
    parts = [p for p in re.split(r"[^A-Za-z0-9]+", spaced.upper()) if p]
    if any(p in _SECRET_WORDS for p in parts):
        return True
    joined = "".join(parts)
    return any(joined.endswith(w) for w in ("APIKEY", "ACCESSKEY", "SECRETKEY", "PRIVATEKEY",
                                             "PASSWORD", "AUTHTOKEN", "SECRET", "TOKEN"))


# ---------------------------------------------------------------- common non-secret values

_COMMON_WORDS = {
    "development", "develop", "dev", "production", "prod", "staging", "stage", "test", "testing",
    "local", "preview", "sandbox", "demo", "ci", "qa", "uat",
    "localhost", "true", "false", "yes", "no", "on", "off", "enabled", "disabled", "none", "null",
}
_COMMON_RE = re.compile(
    r"^(?:\d+(?:\.\d+)?"                                   # plain numbers, ports
    r"|(?:localhost|127\.0\.0\.1|0\.0\.0\.0|::1|\[::1\])(?::\d+)?)$", re.IGNORECASE)


def is_common_value(value):
    return value.lower() in _COMMON_WORDS or bool(_COMMON_RE.match(value))


# ---------------------------------------------------------------- known values

_ENV_LINE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_.-]*)\s*[=:]\s*(.*?)\s*$")
_SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "env", "__pycache__", ".tox", "dist",
              "build", ".claude"}
_ENV_EXAMPLE_SUFFIXES = (".example", ".sample", ".template", ".dist")


def _unquote(value):
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    if " #" in value:  # trailing comment on an unquoted value
        value = value.split(" #", 1)[0].rstrip()
    return value


def _env_files(root, depth=2):
    found = []
    for folder, dirs, files in os.walk(root):
        level = os.path.relpath(folder, root).count(os.sep) + (0 if folder == root else 1)
        dirs[:] = [d for d in dirs if d not in _SKIP_DIRS and level < depth]
        for name in files:
            if name == ".env" or (name.startswith(".env.") and not name.endswith(_ENV_EXAMPLE_SUFFIXES)):
                found.append(os.path.join(folder, name))
    return found


def _parse_env_file(path):
    pairs = []
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                if line.lstrip().startswith("#"):
                    continue
                m = _ENV_LINE.match(line)
                if m:
                    pairs.append((m.group(1), _unquote(m.group(2))))
    except OSError:
        pass
    return pairs


def _keep_value(name, value):
    if len(value) < KNOWN_VALUE_MIN or value == PLACEHOLDER:
        return False
    if name_looks_secret(name):
        return True  # a secret-looking key is never exempt
    return not is_common_value(value)


def known_values(root=None, env=None):
    """Literal values to mask: from .env files under `root` and secret-named env variables."""
    env = os.environ if env is None else env
    values = set()
    if root:
        for path in _env_files(root):
            for name, value in _parse_env_file(path):
                if _keep_value(name, value):
                    values.add(value)
    for name, value in env.items():
        if name_looks_secret(name) and len(value) >= KNOWN_VALUE_MIN:
            values.add(value)
    return sorted(values, key=len, reverse=True)


# ---------------------------------------------------------------- patterns

_P = PLACEHOLDER
_TOKEN_PATTERNS = [re.compile(p) for p in (
    "sk" + r"-(?:ant-)?[A-Za-z0-9_-]{20,}",
    r"(?:ghp|gho|ghs|ghu|ghr)" + r"_[A-Za-z0-9]{30,}",
    "github" + r"_pat_[A-Za-z0-9_]{30,}",
    "npm" + r"_[A-Za-z0-9]{30,}",
    "AK" + r"IA[0-9A-Z]{16}",
    "xo" + r"x[abprs]-[A-Za-z0-9-]{10,}",
)]
_PRIVATE_KEY = re.compile(
    "-----" + r"BEGIN [A-Z ]*PRIVATE KEY-----" + r"(?:.*?-----END [A-Z ]*PRIVATE KEY-----)?", re.S)
_URL_CREDS = re.compile(r"([a-z][a-z0-9+.-]*://)([^/\s:@]+:[^/\s@]+)@", re.I)
_BEARER = re.compile(r"\b([Bb]earer\s+)[A-Za-z0-9._~+/=-]{8,}")
_AUTH_HEADER = re.compile(
    r"(?i)(\bauthorization\b\s*[:=]\s*[\"']?(?:(?:basic|bearer|token|digest|negotiate)\s+)?)([^\s\"']+)")
_ASSIGN = re.compile(
    r"(?P<name>\b[A-Za-z_][A-Za-z0-9_.-]*)(?P<op>\s*=\s*|:\s*)"
    r"(?P<value>\"[^\"\n]*\"|'[^'\n]*'|[^\s\"',;)]+)")


def _mask_assignments(text):
    def repl(m):
        name, op, value = m.group("name"), m.group("op"), m.group("value")
        if not name_looks_secret(name):
            return m.group(0)
        # "key: value" prose is common; only treat ':' as assignment for config-style names.
        if "=" not in op and not (name.isupper() or "_" in name or "-" in name):
            return m.group(0)
        inner = value.strip("\"'")
        if not inner or inner == _P or inner.startswith("[secret") or inner.startswith("$"):
            return m.group(0)
        quote = value[0] if value[0] in "\"'" else ""
        return name + op + quote + _P + quote
    return _ASSIGN.sub(repl, text)


# ---------------------------------------------------------------- high entropy

_LONG_TOKEN = re.compile(r"[A-Za-z0-9+/_-]{32,}")
_WORD_SEGMENT = re.compile(r"^[a-z][a-z._-]{2,}$")
_UUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
_HEX = re.compile(r"^[0-9a-fA-F]{32,64}$")


def _entropy(s):
    counts = {}
    for ch in s:
        counts[ch] = counts.get(ch, 0) + 1
    n = float(len(s))
    return -sum(c / n * math.log(c / n, 2) for c in counts.values())


def looks_path(token):
    """Absolute paths, and paths with at least one plain lowercase-word segment (src/components/...)."""
    if token.startswith("/"):
        return True
    return "/" in token and any(_WORD_SEGMENT.match(seg) for seg in token.split("/"))


_WORD_PART = re.compile(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])|\d+")


def looks_identifier(token):
    """CamelCase or snake_case made of real-looking words (UserProfileCardContainerWithHooks2):
    few, long parts and few digit runs. A random key splits into many one- or two-character parts."""
    parts = _WORD_PART.findall(token)
    if not parts:
        return False
    digits = sum(1 for p in parts if p.isdigit())
    return digits <= 2 and sum(len(p) for p in parts) / float(len(parts)) >= 3.5


def looks_random(token):
    if _UUID.match(token) or _HEX.match(token) or looks_path(token) or looks_identifier(token):
        return False
    if not (re.search(r"[a-z]", token) and re.search(r"[A-Z]", token) and re.search(r"\d", token)):
        return False  # identifiers and paths rarely mix all three; random keys almost always do
    return _entropy(token) >= 4.0


_SEGMENT_TOKEN = re.compile(r"[A-Za-z0-9+_-]{32,}")


def _mask_token(token):
    if not looks_path(token):
        return _P if looks_random(token) else token
    # A path is exempt as a whole, but a secret used as a file or folder name isn't (Phase 9b):
    # each segment is judged like a bare token.
    return _SEGMENT_TOKEN.sub(lambda m: _P if looks_random(m.group(0)) else m.group(0), token)


def _mask_entropy(text):
    return _LONG_TOKEN.sub(lambda m: _mask_token(m.group(0)), text)


# ---------------------------------------------------------------- public API

class Gate:
    """Holds the known values for one project; reuse it for every write in one process."""

    def __init__(self, root=None, env=None):
        self.values = known_values(root, env)

    def scrub(self, text):
        """Return (clean_text, number_of_masks)."""
        if not text:
            return text, 0
        before = text
        for value in self.values:
            if value in text:
                text = text.replace(value, _P)
        for pattern in _TOKEN_PATTERNS:
            text = pattern.sub(_P, text)
        text = _PRIVATE_KEY.sub(_P, text)
        text = _URL_CREDS.sub(lambda m: m.group(1) + _P + "@", text)
        text = _BEARER.sub(lambda m: m.group(1) + _P, text)
        text = _AUTH_HEADER.sub(
            lambda m: m.group(0) if m.group(2).startswith("[secret") else m.group(1) + _P, text)
        text = _mask_assignments(text)
        text = _mask_entropy(text)
        return text, (0 if text == before else text.count(_P) - before.count(_P) or 1)

    def has_secret(self, text):
        """True if scrubbing would change `text`: used as the final check before a write."""
        return bool(text) and self.scrub(text)[0] != text

    def refuse(self, original, clean):
        """True when masking left too little of the text to be worth keeping."""
        def letters(s):
            return len(re.findall(r"[A-Za-z0-9]", s))
        kept = letters(clean.replace(_P, ""))
        total = letters(original)
        return total > 0 and (kept == 0 or kept < total * 0.5)

    def clean(self, text):
        """Scrub `text`; raise SecretRefused if it was mostly a secret."""
        if not text:
            return text
        clean, n = self.scrub(text)
        if n and self.refuse(text, clean):
            raise SecretRefused("refused: the content is a secret")
        return clean
