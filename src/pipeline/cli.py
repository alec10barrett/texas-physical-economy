"""Command line for the data pipeline.

  python src/pipeline/cli.py status            # what's built, how old, any error
  python src/pipeline/cli.py check             # ask each upstream what changed
  python src/pipeline/cli.py run               # rebuild whatever is due
  python src/pipeline/cli.py run twdb_gwdb --force
  python src/pipeline/cli.py run --dry-run
  python src/pipeline/cli.py rollback water_context   # undo the last build
  python src/pipeline/cli.py history [N]
  python src/pipeline/cli.py health            # are the live services OK?

Exit status: 0 when everything is fine, 1 when any build failed (so a
scheduler or CI job can alert on it).
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pipeline import core  # noqa: E402
from pipeline.sources import BY_ID, SOURCES  # noqa: E402


def _age(text, moment=None):
    if not text:
        return "never"
    days = ((moment or core.now()) - core.parse_iso(text)).total_seconds() \
        / 86400
    return f"{days:.1f} d ago" if days >= 1 else \
        f"{days * 24:.0f} h ago"


def status(args):
    state = core.load_state()
    print(f"{'source':22} {'tier':4} {'last built':12} {'max age':8} "
          f"{'state':10} detail")
    bad = False
    for s in SOURCES:
        e = (state.get("sources") or {}).get(s.id) or {}
        age_days = None
        if e.get("last_success"):
            age_days = (core.now() - core.parse_iso(
                e["last_success"])).total_seconds() / 86400
        if e.get("last_error") and (
                not e.get("last_success") or e.get("last_attempt", "")
                > e["last_success"]):
            label, bad = "FAILED", True
        elif age_days is None:
            label = "never built"
        elif age_days > s.max_age_days:
            label = "STALE"
        else:
            label = "ok"
        detail = (e.get("last_error") or "")[:70]
        print(f"{s.id:22} {s.tier:<4} {_age(e.get('last_success')):12} "
              f"{s.max_age_days:g} d{'':4} {label:10} {detail}")
    return 1 if bad else 0


def check(args):
    from pipeline.core import is_due, input_fingerprint
    state = core.load_state()
    for s in core.order(SOURCES):
        try:
            fp = s.probe() if s.probe else (
                input_fingerprint(s, state) if s.needs else None)
            note = ""
        except Exception as exc:
            fp, note = None, f" (probe failed: {type(exc).__name__}: " \
                             f"{str(exc)[:60]})"
        due, why = is_due(s, state, fp)
        print(f"{s.id:22} {'DUE' if due else 'ok ':4} {why}{note}")
    return 0


def run(args):
    unknown = [i for i in args.ids if i not in BY_ID]
    if unknown:
        print(f"unknown source(s): {unknown}; known: {sorted(BY_ID)}")
        return 2
    entries = core.run_all(SOURCES, ids=set(args.ids) or None,
                           force=args.force, dry_run=args.dry_run)
    failed = 0
    for e in entries:
        extra = e.get("error") or (f"{e.get('seconds', 0)} s"
                                   if e["result"] == "ok" else "")
        print(f"{e['source']:22} {e['result']:9} {e['reason']:22} {extra}")
        failed += e["result"] == "failed"
    return 1 if failed else 0


def rollback(args):
    source = BY_ID.get(args.id)
    if not source:
        print(f"unknown source {args.id}")
        return 2
    restored = core.rollback(source)
    print(f"restored: {restored}" if restored else
          "nothing to restore (no previous build kept)")
    state = core.load_state()
    entry = (state.get("sources") or {}).get(args.id)
    if restored and entry:
        entry["fingerprint"] = None      # so the next run rebuilds
        core.save_state(state)
    return 0


def history(args):
    path = core.RUN_LOG
    if not path.exists():
        print("no runs yet")
        return 0
    for line in path.read_text().splitlines()[-args.n:]:
        e = json.loads(line)
        print(f"{e['started']}  {e['source']:20} {e['result']:8} "
              f"{e.get('reason', ''):20} {e.get('error', '')[:80]}")
    return 0


def health(args):
    from pipeline import health as h
    results = h.run_all()
    for name, ok, detail in results:
        print(f"{'ok  ' if ok else 'FAIL'} {name:26} {detail}")
    return 0 if all(ok for _, ok, _ in results) else 1


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.
                                     RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status").set_defaults(fn=status)
    sub.add_parser("check").set_defaults(fn=check)
    r = sub.add_parser("run")
    r.add_argument("ids", nargs="*")
    r.add_argument("--force", action="store_true")
    r.add_argument("--dry-run", action="store_true")
    r.set_defaults(fn=run)
    b = sub.add_parser("rollback")
    b.add_argument("id")
    b.set_defaults(fn=rollback)
    hist = sub.add_parser("history")
    hist.add_argument("n", nargs="?", type=int, default=20)
    hist.set_defaults(fn=history)
    sub.add_parser("health").set_defaults(fn=health)
    args = parser.parse_args(argv)
    sys.exit(args.fn(args))


if __name__ == "__main__":
    main()
