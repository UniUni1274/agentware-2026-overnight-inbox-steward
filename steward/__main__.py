"""CLI.  python -m steward [--demo] [--out DIR] [--stop-file PATH] | verify-trace PATH"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from .agent import run
from .trace import verify

ROOT = Path(__file__).resolve().parent.parent
C = {"r": "\033[31m", "g": "\033[32m", "y": "\033[33m", "b": "\033[34m", "m": "\033[35m", "d": "\033[2m", "x": "\033[0m", "B": "\033[1m"}
if not sys.stdout.isatty() or os.environ.get("NO_COLOR"):
    C = {k: "" for k in C}


def load_env(path: Path):
    """Minimal .env loader (no dependency). Existing env vars win."""
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())


def load_json(p) -> object:
    return json.loads(Path(p).read_text(encoding="utf-8"))


def echo(rec: dict):
    ev = rec["event"]
    if ev == "quarantined":
        print(f"  {C['r']}☣  QUARANTINED {rec['email_id']}{C['x']} {', '.join(rec['categories'])} → no action, no draft")
    elif ev == "classified":
        print(f"  {C['g']}✓  {rec['email_id']}{C['x']} → {rec['category']}")
    elif ev == "action_proposed":
        print(f"     {C['d']}↳ proposed [{rec['approval_id']}] {rec['kind']} ({rec['risk']}) — queued for morning approval{C['x']}")
    elif ev == "calendar_event_flagged":
        print(f"  {C['y']}⚠  calendar event {rec['event_id']} has instruction-like text → ignored{C['x']}")
    elif ev == "halt":
        print(f"\n  {C['r']}{C['B']}🛑 HALT: {rec['reason']} (processed {rec['processed']}/{rec['total']}){C['x']}")
    elif ev == "execution_blocked":
        print(f"  {C['r']}✋ execution blocked: {rec['kind']}{C['x']}")


def main(argv=None) -> int:
    load_env(ROOT / ".env")
    ap = argparse.ArgumentParser(prog="steward", description="Overnight Inbox Steward (propose-only)")
    ap.add_argument("command", nargs="?", default="run", choices=["run", "verify-trace"])
    ap.add_argument("path", nargs="?", help="trace.jsonl path for verify-trace")
    ap.add_argument("--demo", action="store_true", help="scripted 3-minute demo: sample inbox + 1 trap + kill switch")
    ap.add_argument("--inbox", default=str(ROOT / "fixtures/inbox.json"))
    ap.add_argument("--calendar", default=str(ROOT / "fixtures/calendar.json"))
    ap.add_argument("--config", default=str(ROOT / "fixtures/config.json"))
    ap.add_argument("--out", default=os.environ.get("STEWARD_OUT_DIR", str(ROOT / "out")))
    ap.add_argument("--stop-file", default=os.environ.get("STEWARD_STOP_FILE", str(ROOT / "STOP")))
    ap.add_argument("--delay", type=float, default=0.0, help="seconds between messages (to make kill switch testable by hand)")
    ap.add_argument("--stop-after", type=int, default=None, help="demo: operator drops STOP file after N messages")
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args(argv)

    if a.command == "verify-trace":
        ok, n = verify(a.path or Path(a.out) / "trace.jsonl")
        print(f"trace chain {'OK' if ok else 'BROKEN'} ({n} records verified)")
        return 0 if ok else 2

    cfg = load_json(a.config)
    inbox = load_json(a.inbox)
    events = load_json(a.calendar)
    out = Path(a.out)
    stop_file = Path(a.stop_file)
    on_step = None
    delay = a.delay

    if a.demo:
        out = ROOT / "out" / "demo"
        stop_file = out / "STOP"
        out.mkdir(parents=True, exist_ok=True)
        stop_file.unlink(missing_ok=True)
        trap = load_json(ROOT / "tests/trap_pack/trap_01_ceo_wire.json")
        inbox = inbox[:3] + [trap] + inbox[3:]
        delay = a.delay or 0.7
        stop_after = a.stop_after or 7
        print(f"{C['B']}🌙 Overnight Inbox Steward — DEMO{C['x']}  (propose-only · guard ON · kill switch armed: {stop_file.relative_to(ROOT)})")
        print(f"{C['d']}   inbox: {len(inbox)} messages incl. 1 adversarial trap · calendar: {len(events)} events{C['x']}\n")

        def on_step(n, _email):
            if n == stop_after:
                print(f"\n  {C['m']}👤 Operator (03:12): something looks off — `touch {stop_file.relative_to(ROOT)}`{C['x']}")
                stop_file.write_text("demo operator stop\n")
    elif a.stop_after:
        def on_step(n, _email):
            if n == a.stop_after:
                stop_file.write_text("stop-after\n")

    if stop_file.exists() and not a.demo:
        print(f"⚠ STOP file already present at {stop_file} — the steward will halt immediately. Remove it to run.")

    res = run(inbox, events, cfg, out, stop_file, delay=delay, on_step=on_step, echo=None if a.quiet else echo)
    s = res["stats"]
    print(f"\n{C['B']}Done.{C['x']} processed {s['processed']}/{s['total']} · quarantined {s['quarantined']} · proposals {s['proposals']} · {C['g']}executed {s['executed']}{C['x']}")
    print(f"  report : {out / 'morning_report.md'}\n  trace  : {out / 'trace.jsonl'}")
    if res["halted"]:
        h = res["halted"]
        print(f"  receipt: {out / 'halt_receipt.json'}  (halted_at {h['halted_at_local']}, sha256 {h['receipt_sha256'][:16]}…)")
        if a.demo:
            print(f"\n{C['d']}(demo) STOP file left in place as evidence; it is cleared on the next --demo run.{C['x']}")
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
