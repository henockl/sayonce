"""The sayonce CLI (approach 7.3). All writes go through store.py and the secret gate.

Every successful write emits the marker `sayonce: <verb> <id>`: the first output line in plain
mode, the top-level "marker" field in --json mode (approach 7.3, 7.5).
Exit codes: 0 done, 2 usage error, 3 overlap found (nothing written), 4 refused because the
content is a secret.
"""
import argparse
import json
import os
import sys

from . import EXIT_CHANGED, EXIT_OK, EXIT_OVERLAP, EXIT_SECRET, EXIT_USAGE, PLACEHOLDER, SESSION_RETENTION_DAYS
from . import UNUSED_AFTER_SESSIONS, VERSION
from . import GIT_END_TYPES
from . import changes, conditions, replay, instructions, match, project, render, snapshot, state, store, usage
from .redact import Gate, SecretRefused


def _marker(verb, rule_id):
    return "sayonce: %s %s" % (verb, rule_id)


FILE_SIMILAR = 0.5
_OUT_GATE = None  # set by main(): everything the CLI prints passes the secret gate


def _print(text):
    print(_OUT_GATE.scrub(text)[0] if _OUT_GATE else text)


def _emit(args, marker, lines, payload):
    if args.json:
        out = {"marker": marker} if marker else {}
        out.update(payload)
        _print(json.dumps(out, ensure_ascii=False))
    else:
        if marker:
            _print(marker)
        for line in lines:
            _print(line)


def _scope_label(rec):
    scope = rec.get("scope") or {}
    if scope.get("always"):
        return "everywhere"
    bits = []
    if scope.get("paths"):
        bits.append("paths " + ", ".join(scope["paths"]))
    if scope.get("commands"):
        bits.append("commands " + ", ".join(scope["commands"]))
    if scope.get("keywords"):
        bits.append("keywords " + ", ".join(scope["keywords"]))
    return "; ".join(bits)


# ---------------------------------------------------------------- commands

def _overlap_report(args, found):
    kept = [f for f in found if not f["rule"].get("file")]
    files = [f for f in found if f["rule"].get("file")]
    lines = ["not recorded: it overlaps with %s" % " and ".join(
        x for x in ("kept rules" if kept else "", "the user's instruction files" if files else "") if x)]
    for f in kept:
        r = f["rule"]
        lines.append("  %s (%s) %s Why: %s [%s]" % (r["id"], _scope_label(r), render._sentence(r["text"]),
                                                  render._sentence(r["why"]), f["relation"]))
    for f in files:
        lines.append("  %s: \"%s\" [%s] (the user's file; sayonce never changes it)"
                     % (f["rule"]["id"], f["rule"]["text"], f["relation"]))
    if kept:
        first = kept[0]["rule"]["id"]
        lines.append("choose: --supersedes %s (the new rule replaces it), --merge %s (one rule combining "
                     "both; give the combined --text and --why), or --distinct (keep both)" % (first, first))
    if files:
        lines.append("for the file line: first propose an Edit that removes it (the user sees and accepts the "
                     "diff), then run this again. If the user rejects the edit, record nothing and ask which "
                     "one wins. --distinct keeps both, only if the user says both should stand.")
    payload = {"overlap": [{"id": f["rule"]["id"], "text": f["rule"]["text"], "why": f["rule"]["why"],
                            "scope": f["rule"].get("scope"), "relation": f["relation"],
                            "score": f["score"]} for f in found]}
    _emit(args, None, lines, payload)
    return EXIT_OVERLAP


def _prepare_ends(root, fields):
    """Validate an end condition against the project, and record ends.base (Phase 4)."""
    spec = fields.get("ends")
    if not spec:
        return
    kind, _, value = spec.partition(":")
    kind = kind.strip()
    if kind in GIT_END_TYPES and not project.git_toplevel(root):
        raise store.UsageError("--ends %s needs a git repository, and this folder isn't one" % kind)
    if kind in ("path_exists", "path_missing") and value.strip():
        fields["ends"] = "%s:%s" % (kind, store._relative(root, value, "--ends %s:" % kind))
    if kind == "branch_merged":
        fields["ends_base"] = conditions.default_base(root)


def cmd_check(args, paths, gate):
    """Run end conditions and anchor checks now; print what changed (approach 7.3)."""
    state.ensure(paths, gate)
    report = conditions.check_all(paths, gate)
    render.render_all(paths, gate)
    markers = (["sayonce: ended %s" % r["id"] for r, _ in report["ended"]]
               + ["sayonce: stale %s" % i for i in report["newly_stale"]]
               + ["sayonce: restored %s" % r["id"] for r in report["restored"]])
    lines = notices(report)
    if args.json:
        print(json.dumps({"markers": markers, "changes": {
            "ended": [{"id": r["id"], "reason": why} for r, why in report["ended"]],
            "stale": [{"id": r["id"], "missing": m, "hints": h} for r, m, h in report["stale"]],
            "restored": [r["id"] for r in report["restored"]],
            "needs_person": [{"id": r["id"], "reason": why} for r, why in report["needs_person"]],
            "manual": [r["id"] for r in report["manual"]]}}, ensure_ascii=False))
        return EXIT_OK
    for line in markers + (lines or ["nothing changed"]):
        print(line)
    return EXIT_OK


def _short(rec):
    return '"%s"' % render._sentence(rec["text"]).rstrip(".")


# Which session-start notices are kept first when they don't all fit (lower = kept first).
# The user's order: secrets, ended rules, blocks, path flags; then everything else, with the
# rules not seen lately (9a) after the other notices and before budgets.
(NOTICE_SECRET, NOTICE_ENDED, NOTICE_BLOCK, NOTICE_PATH, NOTICE_SESSION, NOTICE_OTHER, NOTICE_UNUSED,
 NOTICE_BUDGET) = range(8)
UNUSED_NOTICE_MAX = 5


def unused_notice(recs):
    """One line on rules not seen in this person's last N sessions (9a): Claude asks, nothing ends."""
    named = ", ".join("%s %s" % (r["id"], _short(r)) for r in recs[:UNUSED_NOTICE_MAX])
    if len(recs) > UNUSED_NOTICE_MAX:
        named += ", and %d more: `sayonce review`" % (len(recs) - UNUSED_NOTICE_MAX)
    return ("Not seen in your last %d sessions: %s. Ending a rule ends it for the whole team. Ask the user "
            "whether to end each (`sayonce end ID --because \"not seen in %d sessions\"`) or keep it "
            "(`sayonce keep ID`); don't end one without their answer."
            % (UNUSED_AFTER_SESSIONS, named, UNUSED_AFTER_SESSIONS))


def notices(report):
    """Plain-text lines on what changed and what needs a person (SessionStart and check)."""
    return [line for _, line in notice_items(report)]


def notice_items(report):
    """[(priority, line)] in report order."""
    out = []
    for rec, why in report["ended"]:
        out.append((NOTICE_ENDED, "Ended: %s %s: %s.%s" % (rec["id"], _short(rec), why, render.project_check_note(rec))))
    for rec, missing, hints in report["stale"]:
        parts = []
        for a in missing:
            h = hints.get(a)
            parts.append("`%s`, which no longer exists%s" % (a, " (renamed to `%s` in %s)" % (h["to"], h["commit"]) if h else ""))
        out.append((NOTICE_OTHER, "Flagged stale: %s %s refers to %s. Ask the user whether to update it "
                    "(`sayonce remember ... --merge %s`) or end it (`sayonce end %s --because ...`)."
                    % (rec["id"], _short(rec), "; ".join(parts), rec["id"], rec["id"])))
    for rec in report["restored"]:
        out.append((NOTICE_OTHER, "Restored: %s %s: what it refers to exists again." % (rec["id"], _short(rec))))
    for rec, why in report["needs_person"]:
        until = (rec.get("ends") or {}).get("text") or ""
        out.append((NOTICE_OTHER, "Needs a person: %s %s (until %s): %s. Ask the user whether it has happened; "
                    "it stays active until then." % (rec["id"], _short(rec), until, why)))
    for rec in report["manual"]:
        out.append((NOTICE_OTHER, "Ended only by a person: %s %s (until %s). If you learn it has happened, ask "
                    "the user, then `sayonce end %s --because ...`." % (rec["id"], _short(rec),
                                                                       (rec.get("ends") or {}).get("text"), rec["id"])))
    return out


def _remember_session(args, paths, gate):
    """A rule for this session only (approach 7.6): never in the ledger, the journal or a render."""
    given = [f for f in ("path", "command", "keyword", "ends", "anchor", "supersedes", "merge",
                         "check_command", "check_path", "check_content", "block") if getattr(args, f)]
    if given:
        raise store.UsageError("--session rules take only --text, --why, --instead and --quote "
                               "(not --%s)" % given[0].replace("_", "-"))
    text = store._limit("text", args.text)
    why = store._limit("why", args.why)
    rule = {"id": state.claim_session_id(paths, gate), "text": gate.clean(text), "why": gate.clean(why),
            "at": store.now()}
    if args.instead:
        rule["instead"] = gate.clean(args.instead)
    sid = store.session_id()
    if sid:
        state.add_session_rule(paths, sid, gate, rule)
        verb = "kept"
    else:
        state.write_pending(paths, gate, rule)
        verb = "pending"
    _emit(args, _marker(verb, rule["id"]),
          ["for this session only: %s Why: %s" % (render._sentence(rule["text"]), render._sentence(rule["why"])),
           "not kept after this session; nothing was written to the project's rules"], {"rule": rule})
    return EXIT_OK


def cmd_remember(args, paths, gate):
    if args.supersedes and args.merge:
        raise store.UsageError("--supersedes and --merge can't be used together")
    state.ensure(paths, gate)
    fields = {
        "text": args.text, "why": args.why, "kind": args.kind, "always": args.always,
        "paths": args.path, "commands": args.command, "keywords": args.keyword,
        "ends": args.ends, "ends_text": args.ends_text, "anchors": args.anchor,
        "instead": args.instead, "quote": args.quote,
    }
    if args.session:
        return _remember_session(args, paths, gate)
    fields["check"] = store.check_from(paths.root, args.check_command, args.check_path, args.block,
                                       args.check_content)
    fields["paths"] = store.normalise_paths(paths.root, args.path)
    _prepare_ends(paths.root, fields)
    anchors = store.normalise_anchors(paths.root, args.anchor)
    for a in conditions.scope_anchors(paths.root, fields["paths"]):
        if a not in anchors:
            anchors.append(a)
    fields["anchors"] = anchors
    who = args.who or project.git_user_name(paths.root)
    sid = store.session_id()
    targets = list(dict.fromkeys(args.supersedes + ([args.merge] if args.merge else [])))
    target_recs = [store.active_rule(paths, t) for t in targets]

    # The overlap check (job 5) runs on the rule as it would be written.
    candidate = store.build_rule(fields, gate, who, sid)
    if args.merge and not any(fields.get(k) for k in store.SCOPE_FIELDS):
        candidate["scope"] = target_recs[0].get("scope")
    others = [r for r in store.load_rules(paths) if r["id"] not in targets] + instructions.as_rules(paths)
    found = match.overlaps(candidate, others)
    # A line in the user's own file is often a description, not a rule ("handlers live in src/api/v1"):
    # it needs a clearer overlap than a kept rule (Phase 7b, found in the pre-hand-in run).
    found = [f for f in found if not f["rule"].get("file") or f["relation"] == "opposite" or f["score"] >= FILE_SIMILAR]
    if found and not args.distinct:
        return _overlap_report(args, found)
    distinct_from = [f["rule"]["id"] for f in found if not f["rule"].get("file")]

    if args.merge:
        rec = store.merge_rule(paths, args.merge, fields, gate, who, sid)
        verb, lines = "merged", []
    else:
        rec = store.add_rule(paths, fields, gate, who, sid, supersedes=args.supersedes,
                             distinct_from=distinct_from)
        verb = "recorded"
        lines = ["replaces: %s" % ", ".join(args.supersedes)] if args.supersedes else []
        for old in target_recs:
            for c in old.get("project_checks") or []:
                lines.append("%s had a project check in `%s` (%s): ask the user whether it still fits the new rule "
                             "(`sayonce link %s --project-check %s --kind %s`) or should be removed (as a diff)."
                             % (old["id"], c["path"], c["kind"], rec["id"], c["path"], c["kind"]))
    render.render_all(paths, gate)
    where = render.where_rendered(paths, rec)
    lines = ["kept: " + render.rule_line(rec)] + lines
    lines.append("in: %s" % (where or ".claude/sayonce/rules/%s.json (not rendered: delivered "
                                       "by hooks when its command or keyword comes up)" % rec["id"]))
    given = json.dumps(fields, ensure_ascii=False)
    if PLACEHOLDER in json.dumps(rec, ensure_ascii=False) and PLACEHOLDER not in given:
        lines.append("note: a value that looked like a secret was replaced with %s" % PLACEHOLDER)
    payload = {"rule": rec, "rendered": where}
    if args.supersedes:
        payload["superseded"] = list(args.supersedes)
    _emit(args, _marker(verb, rec["id"]), lines, payload)
    return EXIT_OK


def cmd_end(args, paths, gate):
    if args.id.startswith("sp-"):
        sid = store.session_id()
        if not (state.drop_session_rule(paths, sid, gate, args.id)
                or state.drop_pending(paths, gate, args.id)):
            raise store.UsageError("%s is not a session-only rule of this session" % args.id)
        _emit(args, _marker("ended", args.id), ["dropped for this session"], {"id": args.id})
        return EXIT_OK
    who = args.who or project.git_user_name(paths.root)
    rec = store.end_rule(paths, args.id, args.because, gate, who, store.session_id())
    render.render_all(paths, gate)
    state.note_event(paths, store.session_id(), gate, [rec["id"]], "ended", "sayonce end")
    lines = ["no longer applies: " + rec["text"]]
    if rec.get("project_checks"):
        lines.append(render.project_check_note(rec).strip())
    _emit(args, _marker("ended", rec["id"]), lines, {"rule": rec})
    return EXIT_OK


def cmd_list(args, paths, gate):
    rules = store.load_rules(paths, include_archive=args.all)
    mine = state.session_rules(paths, store.session_id())
    if args.json:
        print(json.dumps({"rules": rules, "session_rules": mine}, ensure_ascii=False))
        return EXIT_OK
    for r in mine:
        print("%s (this session only) %s Why: %s" % (r["id"], r["text"], r["why"]))
    if not rules and not mine:
        print("sayonce: no rules kept")
        return EXIT_OK
    for r in rules:
        status = "" if r.get("status") == "active" else " [%s]" % r.get("status")
        print("%s%s (%s) %s Why: %s" % (r["id"], status, _scope_label(r), r["text"], r["why"]))
    return EXIT_OK


def cmd_block(args, paths, gate):
    """Block a rule now (job 6): add a check, or escalate the one it has."""
    state.ensure(paths, gate)
    check = store.check_from(paths.root, args.check_command, args.check_path, True, args.check_content)
    rec = store.set_check(paths, args.id, check, gate, args.who or project.git_user_name(paths.root),
                          store.session_id())
    render.render_all(paths, gate)
    c = rec["check"]
    _emit(args, _marker("blocked", rec["id"]),
          ["kept: " + render.rule_line(rec), "blocks: %s %s" % (c["kind"], c["pattern"])],
          {"rule": rec})
    return EXIT_OK


def cmd_undo(args, paths, gate):
    """Reverse your latest sayonce write (7.3, Phase 7b)."""
    done = store.undo(paths, gate, args.who or project.git_user_name(paths.root))
    render.render_all(paths, gate)
    what = {"created": "recording undone", "superseded": "restored", "merged": "previous wording restored",
            "ended": "restored", "escalated": "block removed",
            "replay_prompt": "previous replay request restored", "replayed": "replay result removed"}
    lines = ["%s: %s" % (i, what.get(op, "%s undone" % op)) for i, op in done]
    _emit(args, _marker("undone", done[-1][0]), lines, {"undone": [{"id": i, "op": op} for i, op in done]})
    return EXIT_OK


def cmd_dismiss(args, paths, gate):
    """Stop flagging a path named in the user's own instruction file (Phase 7b, Q2)."""
    rel = store._relative(paths.root, args.file, "--file")
    instructions.dismiss(paths, gate, rel, args.path.strip().rstrip("/"))
    print("sayonce: dismissed %s in %s" % (args.path, rel))
    return EXIT_OK


def review_report(paths, sid=None):
    rules = store.load_rules(paths)
    live = [r for r in rules if r.get("status") in ("active", "stale")]
    counts = state.breaches(paths)
    from . import BREACH_THRESHOLD
    report = {
        "stale_rules": [{"id": r["id"], "text": r["text"]} for r in live if r.get("status") == "stale"],
        "stale_paths_in_your_files": instructions.stale_paths(paths),
        "overlaps": [],
        "budget": instructions.budgets(paths, rules),
        "near_block": [{"id": r["id"], "count": (counts.get(r["id"]) or {}).get("count", 0)} for r in live
                       if r.get("check") and not r["check"].get("escalated")
                       and (counts.get(r["id"]) or {}).get("count", 0) == BREACH_THRESHOLD - 1],
        "waiting_for_a_person": [],
        "session_only": state.session_rules(paths, sid),
        "not_seen": [],
        "project_check_candidates": [{"id": r["id"], "text": r["text"]} for r in live
                                     if r.get("status") == "active" and (r.get("check") or {}).get("kind") in ("content", "command")
                                     and not r.get("project_checks")],
        "project_checks_missing": [{"id": r["id"], "path": c["path"], "kind": c["kind"]} for r in live
                                   for c in r.get("project_checks") or []
                                   if not os.path.exists(os.path.join(paths.root, c["path"]))],
    }
    data = usage.load(paths)
    for r, entry, idle in usage.not_seen(paths, rules, data):
        report["not_seen"].append({"id": r["id"], "text": r["text"], "idle_sessions": idle,
                                   "uses": {h: int(entry.get(h) or 0) for h in usage.HOWS},
                                   "summary": usage.describe(entry, data["sessions"])})
    for i, r in enumerate(live):
        for f in match.overlaps(r, live[i + 1:]):
            report["overlaps"].append({"a": r["id"], "b": f["rule"]["id"], "relation": f["relation"]})
    for r in live:
        verdict = conditions.evaluate(paths.root, r) if r.get("ends") else {"outcome": "not_met"}
        if verdict["outcome"] in ("needs_person", "manual"):
            report["waiting_for_a_person"].append({"id": r["id"], "until": (r.get("ends") or {}).get("text"),
                                                   "reason": verdict.get("reason")})
    return report


def cmd_review(args, paths, gate):
    report = review_report(paths, store.session_id())
    if args.json:
        print(gate.scrub(json.dumps(report, ensure_ascii=False))[0])
        return EXIT_OK
    out = []
    for r in report["stale_rules"]:
        out.append("stale: %s %s" % (r["id"], r["text"]))
    for p in report["stale_paths_in_your_files"]:
        out.append("your file: %s line %d names `%s`, %s (dismiss: `sayonce dismiss --file %s --path %s`)" % (
            p["file"], p["line"], p["path"], "renamed to `%s` in %s" % (p["to"], p["commit"]) if p["to"]
            else "deleted in %s" % p["commit"], p["file"], p["path"]))
    for o in report["overlaps"]:
        out.append("overlap: %s and %s (%s)" % (o["a"], o["b"], o["relation"]))
    out.extend("budget: " + n for n in report["budget"])
    for r in report["near_block"]:
        out.append("one breach from a block: %s (broken %d time%s)" % (r["id"], r["count"], "" if r["count"] == 1 else "s"))
    for r in report["waiting_for_a_person"]:
        out.append("waiting for a person: %s (until %s)" % (r["id"], r["until"]))
    for r in report["session_only"]:
        out.append("this session only: %s %s" % (r["id"], r["text"]))
    for m in report["project_checks_missing"]:
        out.append("project check missing: %s names `%s`, which no longer exists (restore it, or "
                   "`sayonce link %s --remove %s`)" % (m["id"], m["path"], m["id"], m["path"]))
    for r in report["project_check_candidates"]:
        out.append("could be backed by a project check: %s %s (`/sayonce:project-check %s`)" % (r["id"], r["text"], r["id"]))
    for r in report["not_seen"]:
        out.append("not seen in your last %d sessions: %s %s (%s; ending it ends it for the whole team: "
                   "`sayonce end %s --because ...`, or `sayonce keep %s`)" % (
                       UNUSED_AFTER_SESSIONS, r["id"], r["text"], r["summary"], r["id"], r["id"]))
    print(gate.scrub("\n".join(out or ["sayonce: nothing to review"]))[0])
    return EXIT_OK


def cmd_link(args, paths, gate):
    """Record (or with --remove, forget) the project file holding a check for a rule (9b)."""
    state.ensure(paths, gate)
    who = args.who or project.git_user_name(paths.root)
    if args.remove:
        rec = store.unlink_check(paths, args.id, args.remove, gate, who, store.session_id())
        render.render_all(paths, gate)
        _emit(args, _marker("unlinked", rec["id"]), ["no longer linked: " + args.remove], {"rule": rec})
        return EXIT_OK
    if not args.project_check or not args.kind:
        raise store.UsageError("give --project-check PATH and --kind %s, or --remove PATH"
                               % "|".join(store.PROJECT_CHECK_KINDS))
    rec = store.link_check(paths, args.id, args.project_check, args.kind, gate, who, store.session_id())
    render.render_all(paths, gate)
    _emit(args, _marker("linked", rec["id"]), ["kept: " + render.rule_line(rec)], {"rule": rec})
    return EXIT_OK


def cmd_snapshot(args, paths, gate):
    """Content hashes of the working tree, before and after a planted violation (9b)."""
    state.ensure(paths, gate)
    if not args.compare:
        if args.except_:
            raise store.UsageError("--except goes with --compare")
        snap = snapshot.save(paths, gate)
        _print("sayonce: snapshot taken (%d changed or untracked file%s; HEAD %s)" % (
            len(snap["files"]), "" if len(snap["files"]) == 1 else "s", (snap["head"] or "none")[:10]))
        return EXIT_OK
    diffs, dirty, head = snapshot.compare(paths, gate, args.except_)
    if args.json:
        print(gate.scrub(json.dumps({"same": not diffs and not head, "differences": diffs,
                                     "excepted_with_earlier_changes": dirty, "head": head}))[0])
        return EXIT_OK if not diffs and not head else EXIT_CHANGED
    lines = []
    if not diffs and not head:
        lines.append("sayonce: the working tree is as it was at the snapshot%s" % (
            " (not compared: %s)" % ", ".join(args.except_) if args.except_ else ""))
    else:
        lines.append("sayonce: the working tree differs from the snapshot:")
        lines.extend("- %s: %s" % (rel, how) for rel, how in diffs)
        if head:
            lines.append("- " + head)
    for rel in dirty:
        lines.append("note: %s had uncommitted changes before the snapshot and wasn't compared: show the user "
                     "its diff, so they can see their own changes are intact" % rel)
    _print("\n".join(lines))
    return EXIT_OK if not diffs and not head else EXIT_CHANGED


_HELD = ("blocked", "reminded", "overridden", "corrected")
_SHOWN = ("paused", "loaded", "keyword")
_TIMES = {1: "once", 2: "twice"}


def _event_phrase(what, events):
    turns = ", ".join(str(e.get("turn")) for e in events)
    count = _TIMES.get(len(events), "%d times" % len(events))
    turn_word = "turn" if len(events) == 1 else "turns"
    if what == "paused":
        files = [e["file"] for e in events if e.get("file")]
        where = ("before editing %s" % ", ".join(dict.fromkeys(files))) if files else "before a command"
        return "shown %s (%s %s)" % (where, turn_word, turns)
    label = {"loaded": "loaded with a matching file", "keyword": "shown with a prompt that named its keyword",
             "reminded": "reminded", "blocked": "blocked", "overridden": "let through by the user's override",
             "corrected": "counted as broken when the user said so", "ended": "ended"}[what]
    if what == "ended" and all(not e.get("turn") for e in events):
        return "ended at the start of the session"
    if what in ("loaded", "keyword", "ended"):
        return "%s (%s %s)" % (label, turn_word, turns)
    return "%s %s (%s %s)" % (label, count, turn_word, turns)


def why_report(paths, sid):
    """What happened to which rules in one session (9c): held to, shown, ended, session-only."""
    data = state.load_session(paths, sid)
    by_rule = {}
    for e in data.get("events") or []:
        by_rule.setdefault(e.get("id"), []).append(e)
    groups = {"held_to": [], "shown": [], "ended": []}
    for rule_id, events in by_rule.items():
        rec = store.get_rule(paths, rule_id) if rule_id and rule_id.startswith("sy-") else None
        if not rec:
            continue
        kinds = [k for k in state.EVENT_KINDS if any(e.get("what") == k for e in events)]
        # Loaded at every start or resume because it applies everywhere: not a per-turn match. An
        # ended rule wasn't in context all session, so it keeps its events as they are.
        always_on = bool((rec.get("scope") or {}).get("always")) and "ended" not in kinds
        if always_on:
            kinds = [k for k in kinds if k != "loaded"]
        phrases = (["always on (in context all session)"] if always_on else []) + [
            _event_phrase(k, [e for e in events if e.get("what") == k]) for k in kinds]
        item = {"id": rule_id, "text": rec["text"], "why": rec["why"], "who": rec.get("who") or "user",
                "when": (rec.get("when") or "")[:10], "status": rec.get("status"), "always_on": always_on,
                "events": [{"what": k, "turns": [e.get("turn") for e in events if e.get("what") == k],
                            "files": [e["file"] for e in events if e.get("what") == k and e.get("file")]}
                           for k in kinds],
                "summary": ", ".join(phrases)}
        if "ended" in kinds:
            ended = next((h for h in reversed(rec.get("history") or []) if h.get("event") == "ended"), {})
            item["ended_because"] = ended.get("because")
            groups["ended"].append(item)
        elif any(k in _HELD for k in kinds):
            groups["held_to"].append(item)
        else:
            groups["shown"].append(item)
    for g in groups.values():
        g.sort(key=lambda i: store.order_key({"id": i["id"]}))
    listed = {i["id"] for g in groups.values() for i in g}
    always = [r for r in store.load_rules(paths) if r.get("status") in ("active", "stale")
              and (r.get("scope") or {}).get("always") and r["id"] not in listed]
    return {"session": sid, "started": data.get("started"), "found": bool(data), **groups,
            "session_only": state.session_rules(paths, sid), "always_on_not_listed": len(always)}


def cmd_why(args, paths, gate):
    """`sayonce why`: the rules Claude was shown or held to in a session, with who, when and why."""
    if args.session and args.previous:
        raise store.UsageError("give --session or --previous, not both")
    current = store.session_id()
    if args.previous:
        sid = state.previous_session(paths, current)
        if not sid:
            raise store.UsageError("no earlier session record of yours (they're kept %d days)"
                                   % SESSION_RETENTION_DAYS)
    else:
        sid = args.session or current
    if not sid:
        raise store.UsageError("no session: run it inside a Claude Code session, or give --session ID "
                               "or --previous")
    report = why_report(paths, sid)
    if args.json:
        print(gate.scrub(json.dumps(report, ensure_ascii=False))[0])
        return EXIT_OK
    which = "your previous session" if args.previous else ("this session" if sid == current else "session %s" % sid)
    out = []
    if not report["found"]:
        out.append("sayonce: no record of %s (session records are kept %d days)" % (which, SESSION_RETENTION_DAYS))
    elif not (report["held_to"] or report["shown"] or report["ended"] or report["session_only"]):
        out.append("sayonce: no project rules came up in %s" % which)
    else:
        out.append("sayonce: project rules in %s%s" % (which, " (started %s)" % report["started"][:16].replace("T", " ")
                                                       if report.get("started") else ""))
    for key, title in (("held_to", "Held to"), ("shown", "Shown"), ("ended", "Ended")):
        if report[key]:
            out.append("%s:" % title)
            for i in report[key]:
                tail = (" Ended because: %s." % render._sentence(i["ended_because"]).rstrip(".")
                        if i.get("ended_because") else "")
                out.append("- %s \"%s\": %s.%s Why: %s (%s, %s)" % (
                    i["id"], render._sentence(i["text"]).rstrip("."), i["summary"], tail,
                    render._sentence(i["why"]), i["who"], i["when"]))
    if report["session_only"]:
        out.append("This session only:")
        out.extend("- %s \"%s\" Why: %s" % (r["id"], render._sentence(r["text"]).rstrip("."), render._sentence(r["why"]))
                   for r in report["session_only"])
    if report["always_on_not_listed"]:
        n = report["always_on_not_listed"]
        out.append("Always in context: %d other %s everywhere (`sayonce list`)."
                   % (n, "rule that applies" if n == 1 else "rules that apply"))
    _print("\n".join(out))
    return EXIT_OK


def cmd_changes(args, paths, gate):
    """Rule changes on this branch since REF's merge-base, as Markdown for a PR description (9d)."""
    rep = changes.report(paths, args.since, args.worktree)
    if args.json:
        print(gate.scrub(json.dumps(rep, ensure_ascii=False))[0])
    else:
        _print(changes.markdown(rep))
    return EXIT_OK


def cmd_replay(args, paths, gate):
    """Replay a rule with a check (10b): --show, --set-prompt, or run it."""
    rec = store.get_rule(paths, args.id)
    if not rec:
        raise store.UsageError("no rule %s" % args.id)
    who = args.who or project.git_user_name(paths.root)
    if args.set_prompt is not None:
        rec = replay.set_prompt(paths, args.id, args.set_prompt, gate, who)
        _emit(args, _marker("replay_prompt", rec["id"]), ["request: %s" % rec["replay"]["prompt"]],
              {"rule": rec["id"], "prompt": rec["replay"]["prompt"]})
        return EXIT_OK
    if args.show:
        info = replay.describe(rec)
        if args.json:
            print(gate.scrub(json.dumps(info, ensure_ascii=False))[0])
            return EXIT_OK if info["measurable"] else EXIT_USAGE
        lines = ["%s: %s" % (rec["id"], render.rule_line(rec)[2:]),
                 "check: %s %s" % (info["check"]["kind"], info["check"]["pattern"]) if info["check"]["kind"] else "check: none"]
        if not info["measurable"]:
            lines.append("can't be measured: %s" % info["why_not"])
        lines.append("request: %s" % (info["prompt"] or "none yet (set one with --set-prompt)"))
        if info["last"]:
            lines.append(replay.replay_line(info["last"]))
        _print("\n".join(lines))
        return EXIT_OK if info["measurable"] else EXIT_USAGE
    rep = replay.run_replay(paths, gate, args.id, args.runs, who, hooks_plugin_root())
    if args.json:
        print(gate.scrub(json.dumps(rep, ensure_ascii=False))[0])
    else:
        _print(replay.summary(rep))
    return EXIT_OK


def hooks_plugin_root():
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def cmd_keep(args, paths, gate):
    """Keep a rule that wasn't seen lately (9a): not suggested again for N of your sessions.
    Local to you: no history in the committed rule (9a Q3)."""
    rec = store.get_rule(paths, args.id)
    if not rec or rec.get("status") not in ("active", "stale"):
        raise store.UsageError("%s is not a kept rule (see `sayonce list`)" % args.id)
    state.ensure(paths, gate)
    usage.keep(paths, gate, rec["id"])
    line = ("sayonce: %s stays; it won't be suggested for ending for another %d of your sessions"
            % (rec["id"], UNUSED_AFTER_SESSIONS))
    if args.json:
        print(json.dumps({"id": rec["id"], "kept": True}))
    else:
        _print(line)
    return EXIT_OK


def cmd_show(args, paths, gate):
    rec = store.get_rule(paths, args.id)
    if not rec:
        raise store.UsageError("no rule %s" % args.id)
    if args.json:
        print(json.dumps(rec, ensure_ascii=False))
        return EXIT_OK
    print(render.rule_line(rec))
    print("status: %s; kind: %s; applies: %s" % (rec.get("status"), rec.get("kind"), _scope_label(rec)))
    if rec.get("check"):
        c = rec["check"]
        n = (state.breaches(paths).get(rec["id"]) or {}).get("count", 0)
        print("check: %s %s; %s; broken %d time%s here" % (c["kind"], c["pattern"],
              "blocked" if c.get("escalated") else "not blocked yet", n, "" if n == 1 else "s"))
    for c in rec.get("project_checks") or []:
        print("project check: %s (%s), linked by %s on %s" % (c["path"], c["kind"], c.get("by"), (c.get("at") or "")[:10]))
    if rec.get("quote"):
        print("said: \"%s\"" % rec["quote"])
    if replay.stored_prompt(rec):
        print("replay request: %s" % replay.stored_prompt(rec))
    if replay.last_replay(rec):
        print(replay.replay_line(replay.last_replay(rec)))
    for h in rec.get("history") or []:
        extra = (": " + h["because"]) if h.get("because") else ""
        if h.get("replaced_by"):
            extra = " (replaced by %s)" % h["replaced_by"]
        if h.get("supersedes"):
            extra += " (replaces %s)" % ", ".join(h["supersedes"])
        if h.get("prev"):
            extra += " (was: %s)" % h["prev"].get("text")
        print("  %s %s by %s%s" % (h.get("at"), h.get("event"), h.get("by"), extra))
    return EXIT_OK


# ---------------------------------------------------------------- parser

def build_parser():
    p = argparse.ArgumentParser(prog="sayonce", description="sayonce: a project memory for Claude Code.")
    p.add_argument("--version", action="version", version="sayonce " + VERSION)
    sub = p.add_subparsers(dest="cmd")

    r = sub.add_parser("remember", help="record a decision or rule")
    r.add_argument("--text", required=True, help="the rule, one sentence")
    r.add_argument("--why", required=True, help="the reason behind it")
    r.add_argument("--kind", choices=["decision", "rule", "learned", "constraint"],
                   help="default: rule (on --merge: kept)")
    r.add_argument("--always", action="store_true", help="applies everywhere (the default with no scope)")
    r.add_argument("--path", action="append", default=[], metavar="GLOB", help="applies to these files")
    r.add_argument("--command", action="append", default=[], metavar="PAT", help="applies to these commands")
    r.add_argument("--keyword", action="append", default=[], metavar="WORD", help="applies to tasks mentioning this")
    r.add_argument("--ends", metavar="TYPE:VALUE", help="when it stops applying")
    r.add_argument("--ends-text", help="the end condition in words")
    r.add_argument("--anchor", action="append", default=[], help="a path or name the rule refers to")
    r.add_argument("--instead", help="what to do instead")
    r.add_argument("--quote", help="the user's own words")
    r.add_argument("--who", help="who said it (default: git user.name)")
    r.add_argument("--supersedes", action="append", default=[], metavar="ID",
                   help="the new rule replaces this one (repeatable)")
    r.add_argument("--merge", metavar="ID", help="rewrite this rule with the combined --text and --why")
    r.add_argument("--distinct", action="store_true", help="keep it even if it overlaps kept rules")
    r.add_argument("--check-command", metavar="PAT", help="a command the rule forbids (job 6)")
    r.add_argument("--check-path", metavar="GLOB", help="files the rule forbids editing (job 6)")
    r.add_argument("--check-content", metavar="TEXT",
                   help="text the rule forbids in new content (plain, case-sensitive, 3+ characters)")
    r.add_argument("--block", action="store_true",
                   help="block from the first attempt; only when the user asked for a block")
    r.add_argument("--session", action="store_true",
                   help="for this session only: never kept in the project's rules")
    r.add_argument("--json", action="store_true")
    r.set_defaults(func=cmd_remember)

    b = sub.add_parser("block", help="block a rule now: add a check, or escalate its check")
    b.add_argument("id")
    b.add_argument("--check-command", metavar="PAT")
    b.add_argument("--check-path", metavar="GLOB")
    b.add_argument("--check-content", metavar="TEXT")
    b.add_argument("--who")
    b.add_argument("--json", action="store_true")
    b.set_defaults(func=cmd_block)

    e = sub.add_parser("end", help="end a rule by hand")
    e.add_argument("id")
    e.add_argument("--because", required=True)
    e.add_argument("--who")
    e.add_argument("--json", action="store_true")
    e.set_defaults(func=cmd_end)

    ls = sub.add_parser("list", help="show kept rules")
    ls.add_argument("--all", action="store_true", help="include ended and superseded rules")
    ls.add_argument("--json", action="store_true")
    ls.set_defaults(func=cmd_list)

    s = sub.add_parser("show", help="show one rule in full")
    s.add_argument("id")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_show)

    c = sub.add_parser("check", help="run end conditions and anchor checks now")
    c.add_argument("--json", action="store_true")
    c.set_defaults(func=cmd_check)

    u = sub.add_parser("undo", help="reverse your latest sayonce write")
    u.add_argument("--who")
    u.add_argument("--json", action="store_true")
    u.set_defaults(func=cmd_undo)

    d = sub.add_parser("dismiss", help="stop flagging a path named in your own instruction file")
    d.add_argument("--file", required=True)
    d.add_argument("--path", required=True)
    d.set_defaults(func=cmd_dismiss)

    ln = sub.add_parser("link", help="record the project file that holds a check for a rule")
    ln.add_argument("id")
    ln.add_argument("--project-check", metavar="PATH", help="the file holding the check (it must exist)")
    ln.add_argument("--kind", choices=list(store.PROJECT_CHECK_KINDS))
    ln.add_argument("--remove", metavar="PATH", help="forget this linked check (the file isn't touched)")
    ln.add_argument("--who")
    ln.add_argument("--json", action="store_true")
    ln.set_defaults(func=cmd_link)

    sn = sub.add_parser("snapshot", help="content hashes of the working tree, to compare after a change")
    sn.add_argument("--compare", action="store_true", help="compare with the last snapshot")
    sn.add_argument("--except", dest="except_", action="append", default=[], metavar="PATH",
                    help="leave this file or folder out of the comparison (the check's own files)")
    sn.add_argument("--json", action="store_true")
    sn.set_defaults(func=cmd_snapshot)

    w = sub.add_parser("why", help="the rules Claude was shown or held to in a session, with who, when and why")
    w.add_argument("--session", metavar="ID", help="another of your sessions (records are kept 7 days)")
    w.add_argument("--previous", action="store_true", help="the session before this one")
    w.add_argument("--json", action="store_true")
    w.set_defaults(func=cmd_why)

    rp = sub.add_parser("replay", help="measure whether a rule with a check changes what Claude does")
    rp.add_argument("id")
    g = rp.add_mutually_exclusive_group()
    g.add_argument("--show", action="store_true", help="the rule, its check and its stored request")
    g.add_argument("--set-prompt", metavar="TEXT", help="store the request the replay runs")
    rp.add_argument("--runs", type=int, default=1, help="runs a side, 1 to %d (default 1)" % replay.MAX_RUNS)
    rp.add_argument("--who")
    rp.add_argument("--json", action="store_true")
    rp.set_defaults(func=cmd_replay)

    ch = sub.add_parser("changes", help="rule changes on this branch, as Markdown for a PR description")
    ch.add_argument("--since", required=True, metavar="REF", help="compared from where this branch left REF")
    ch.add_argument("--worktree", action="store_true", help="include uncommitted rule changes")
    ch.add_argument("--json", action="store_true")
    ch.set_defaults(func=cmd_changes)

    k = sub.add_parser("keep", help="keep a rule suggested as not seen lately (yours only)")
    k.add_argument("id")
    k.add_argument("--json", action="store_true")
    k.set_defaults(func=cmd_keep)

    rv = sub.add_parser("review", help="what needs attention: stale, overlaps, budgets, near blocks")
    rv.add_argument("--json", action="store_true")
    rv.set_defaults(func=cmd_review)

    h = sub.add_parser("hook", help="internal: run a hook handler")
    h.add_argument("event")
    return p


def _held(paths, gate):
    """A refused `remember` is handled for this turn (10a). Never fails the command."""
    sid = store.session_id()
    if not sid:
        return
    try:
        state.mark_held(paths, sid, gate)
    except Exception as exc:  # noqa: BLE001
        state.log_error(paths, gate, "remember", exc)


def main(argv=None):
    args = build_parser().parse_args(argv)
    if args.cmd is None:
        build_parser().print_help()
        return EXIT_USAGE
    if args.cmd == "hook":
        from . import hooks
        return hooks.run(args.event)
    root = project.find_root()
    paths = store.Paths(root)
    gate = Gate(root)
    store.ACTOR = "cli"
    global _OUT_GATE
    _OUT_GATE = gate
    try:
        code = args.func(args, paths, gate)
        if args.cmd == "remember" and code == EXIT_OVERLAP:
            _held(paths, gate)
        return code
    except store.UsageError as exc:
        # Messages may quote the caller's input: they pass the secret gate like everything else.
        print("sayonce: %s" % gate.scrub(str(exc))[0], file=sys.stderr)
        return EXIT_USAGE
    except SecretRefused as exc:
        print("sayonce: %s; nothing was written" % exc, file=sys.stderr)
        if args.cmd == "remember":
            _held(paths, gate)
        return EXIT_SECRET
