"""The sayonce CLI (approach 7.3). All writes go through store.py and the secret gate.

Every successful write emits the marker `sayonce: <verb> <id>`: the first output line in plain
mode, the top-level "marker" field in --json mode (approach 7.3, 7.5).
Exit codes: 0 done, 2 usage error, 3 overlap found (nothing written), 4 refused because the
content is a secret.
"""
import argparse
import json
import sys

from . import EXIT_OK, EXIT_OVERLAP, EXIT_SECRET, EXIT_USAGE, PLACEHOLDER, VERSION
from . import GIT_END_TYPES
from . import conditions, match, project, render, state, store
from .redact import Gate, SecretRefused


def _marker(verb, rule_id):
    return "sayonce: %s %s" % (verb, rule_id)


def _emit(args, marker, lines, payload):
    if args.json:
        out = {"marker": marker} if marker else {}
        out.update(payload)
        print(json.dumps(out, ensure_ascii=False))
    else:
        if marker:
            print(marker)
        for line in lines:
            print(line)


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
    lines = ["not recorded: it overlaps with kept rules"]
    for f in found:
        r = f["rule"]
        lines.append("  %s (%s) %s Why: %s [%s]" % (r["id"], _scope_label(r), render._sentence(r["text"]),
                                                  render._sentence(r["why"]), f["relation"]))
    first = found[0]["rule"]["id"]
    lines.append("choose: --supersedes %s (the new rule replaces it), --merge %s (one rule combining "
                 "both; give the combined --text and --why), or --distinct (keep both)" % (first, first))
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


def notices(report):
    """Plain-text lines on what changed and what needs a person (SessionStart and check)."""
    out = []
    for rec, why in report["ended"]:
        out.append("Ended: %s %s: %s." % (rec["id"], _short(rec), why))
    for rec, missing, hints in report["stale"]:
        parts = []
        for a in missing:
            h = hints.get(a)
            parts.append("`%s`, which no longer exists%s" % (a, " (renamed to `%s` in %s)" % (h["to"], h["commit"]) if h else ""))
        out.append("Flagged stale: %s %s refers to %s. Ask the user whether to update it "
                   "(`sayonce remember ... --merge %s`) or end it (`sayonce end %s --because ...`)."
                   % (rec["id"], _short(rec), "; ".join(parts), rec["id"], rec["id"]))
    for rec in report["restored"]:
        out.append("Restored: %s %s: what it refers to exists again." % (rec["id"], _short(rec)))
    for rec, why in report["needs_person"]:
        until = (rec.get("ends") or {}).get("text") or ""
        out.append("Needs a person: %s %s (until %s): %s. Ask the user whether it has happened; "
                   "it stays active until then." % (rec["id"], _short(rec), until, why))
    for rec in report["manual"]:
        out.append("Ended only by a person: %s %s (until %s). If you learn it has happened, ask the "
                   "user, then `sayonce end %s --because ...`." % (rec["id"], _short(rec),
                                                                 (rec.get("ends") or {}).get("text"), rec["id"]))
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
    others = [r for r in store.load_rules(paths) if r["id"] not in targets]
    found = match.overlaps(candidate, others)
    if found and not args.distinct:
        return _overlap_report(args, found)
    distinct_from = [f["rule"]["id"] for f in found]

    if args.merge:
        rec = store.merge_rule(paths, args.merge, fields, gate, who, sid)
        verb, lines = "merged", []
    else:
        rec = store.add_rule(paths, fields, gate, who, sid, supersedes=args.supersedes,
                             distinct_from=distinct_from)
        verb = "recorded"
        lines = ["replaces: %s" % ", ".join(args.supersedes)] if args.supersedes else []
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
    _emit(args, _marker("ended", rec["id"]), ["no longer applies: " + rec["text"]], {"rule": rec})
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
    if rec.get("quote"):
        print("said: \"%s\"" % rec["quote"])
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

    h = sub.add_parser("hook", help="internal: run a hook handler")
    h.add_argument("event")
    return p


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
    try:
        return args.func(args, paths, gate)
    except store.UsageError as exc:
        # Messages may quote the caller's input: they pass the secret gate like everything else.
        print("sayonce: %s" % gate.scrub(str(exc))[0], file=sys.stderr)
        return EXIT_USAGE
    except SecretRefused as exc:
        print("sayonce: %s; nothing was written" % exc, file=sys.stderr)
        return EXIT_SECRET
