"""sayonce: a project memory for Claude Code.

Hooks decide when; the session's own Claude decides what; this package does the rest
(storing, rendering, redacting). Standard library only, Python 3.9 compatible.
"""

VERSION = "1.0.0"

# Environment variables. SessionStart exports both SAYONCE_* through CLAUDE_ENV_FILE.
ROOT_VAR = "SAYONCE_ROOT"
SESSION_VARS = ("SAYONCE_SESSION_ID", "CLAUDE_CODE_SESSION_ID")  # read in this order

# Rule records (approach 7.2).
KINDS = ("decision", "rule", "learned", "constraint")
END_TYPES = ("date", "branch_merged", "branch_exists", "tag_exists",
             "path_exists", "path_missing", "manual")
END_TYPES_LATER = ("file_contains", "file_lacks")  # P2: refused until supported
END_TYPES_WITHOUT_VALUE = ("manual",)
GIT_END_TYPES = ("branch_merged", "branch_exists", "tag_exists")
STATUSES = ("active", "stale", "ended", "superseded", "undone")
TEXT_MAX = 200
QUOTE_MAX = 300

# Constants (approach 7.5).
MAX_INJECT_CHARS = 2000
SESSION_RETENTION_DAYS = 7
KNOWN_VALUE_MIN = 6
PLACEHOLDER = "[secret removed]"
EDIT_TOOLS = ("Edit", "Write", "NotebookEdit")
BREACH_THRESHOLD = 2              # from the 2nd breach of a shown rule, deny (job 6)
MARKER_MAX_AGE_SECONDS = 60      # a write marker counts only if its history entry is this fresh
UNUSED_AFTER_SESSIONS = 10       # a rule not seen in this many of your sessions is suggested for ending (9a)

# Overlap check (job 5): Jaccard word overlap, lower bar for opposite directions.
OVERLAP_SIMILAR = 0.4
OVERLAP_OPPOSITE = 0.3
OVERLAP_MAX_CANDIDATES = 3

# Exit codes (approach 7.3).
EXIT_OK = 0
EXIT_USAGE = 2
EXIT_OVERLAP = 3
EXIT_SECRET = 4
EXIT_CHANGED = 5   # sayonce snapshot --compare: the working tree differs
