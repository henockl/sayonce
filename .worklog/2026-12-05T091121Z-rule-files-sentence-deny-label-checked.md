**Their words:**

Before I commit, I have some minor suggestions regarding the points you mentioned under `things worth knowing`
1. The extra pause after claude read the rule file is fine as it is. I think if we add some factual sentence to the SessionStart description (something like "sayonce's rules reach you automatically when you work on matching files. its files don't need to be opened.") then claude has no reason to open them.
2. I feel that we should do a quick check of the "hook error" label. Probably the pause is sent as an error and that is showing up as an error. if we use a structured response instead (the hook exits, and prints JSON with "permissionDecision: 'Deny'" and the reason), that may show a cleaner label

**What I did:**

- I added their sentence to the `SessionStart` description, covering commands as well: rules reach Claude automatically on matching files and commands, and its files don't need to be opened. The description is 1,559 characters; the tests still pass on both Pythons. A rerun of scenario 3 had Claude open no rule files.
- I checked the label with a throwaway probe plugin in four modes: JSON `permissionDecision: "deny"` (what sayonce already sends), exit code 2, JSON deny with `suppressOutput`, and `decision: "block"`. All four arrived as `PreToolUse:Write hook error: <reason>` with `is_error: true`, and exit code 2 also showed the hook's command line. So the label is Claude Code's, and sayonce's structured deny is already the cleanest form.
- I recorded both findings in `DECISIONS.md`. I committed nothing.

**Files changed:**

- `solution/sayonce/hooks.py`, `DECISIONS.md`

**Where it stands:**

Phase 3 is waiting for their commit. I offered an optional change to the pause wording, which begins "sayonce (not an error): …", so the label reads better; it isn't made.
