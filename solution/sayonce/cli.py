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
from . import match, project, render, state, store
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
    fields["paths"] = store.normalise_paths(paths.root, args.path)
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
    who = args.who or project.git_user_name(paths.root)
    rec = store.end_rule(paths, args.id, args.because, gate, who, store.session_id())
    render.render_all(paths, gate)
    _emit(args, _marker("ended", rec["id"]), ["no longer applies: " + rec["text"]], {"rule": rec})
    return EXIT_OK


def cmd_list(args, paths, gate):
    rules = store.load_rules(paths, include_archive=args.all)
    if args.json:
        print(json.dumps({"rules": rules}, ensure_ascii=False))
        return EXIT_OK
    if not rules:
        print("sayonce: no rules kept")
        return EXIT_OK
    for r in rules:
        status = "" if r.get("status") == "active" else " [%s]" % r.get("status")
        print("%s%s (%s) %s Why: %s" % (r["id"], status, _scope_label(r), r["text"], r["why"]))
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
    r.add_argument("--json", action="store_true")
    r.set_defaults(func=cmd_remember)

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
    try:
        gate = Gate(root)
        return args.func(args, paths, gate)
    except store.UsageError as exc:
        print("sayonce: %s" % exc, file=sys.stderr)
        return EXIT_USAGE
    except SecretRefused as exc:
        print("sayonce: %s; nothing was written" % exc, file=sys.stderr)
        return EXIT_SECRET
