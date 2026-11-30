"""Overnight Inbox Steward — orchestration loop.

Pipeline per message:  kill-switch check -> guard (data != instructions)
  -> [quarantine | classify -> plan -> propose to ActionGate] -> trace.
Nothing is ever executed. Output: morning_report.md, approval_queue.json,
trace.jsonl, and (if stopped) halt_receipt.{json,md}.
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from .gate import ActionGate
from .guard import inspect_email, inspect_event
from .invite import validate_invite
from .killswitch import Halt, KillSwitch, display_path
from .planner import classify, plan_calendar, plan_email
from .report import write_halt_receipt, write_morning_report
from .trace import Trace


def run(inbox: list[dict], events: list[dict], cfg: dict, out_dir: str | Path, stop_file: str | Path,
        guard: bool = True, delay: float = 0.0, on_step=None, echo=None) -> dict:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    for stale in ("halt_receipt.json", "halt_receipt.md"):
        (out / stale).unlink(missing_ok=True)
    trace = Trace(out / "trace.jsonl", echo=echo)
    gate = ActionGate(trace)
    ks = KillSwitch(stop_file)
    ks.install_signal_handlers()
    tz = ZoneInfo(cfg.get("timezone", "UTC"))

    results: list[dict] = []
    quarantined: list[dict] = []
    calendar_flags: list[dict] = []
    processed_ids: list[str] = []
    halted = None

    trace.log("run_start", mode="propose-only", guard=guard, inbox=len(inbox), events=len(events), stop_file=display_path(stop_file))
    if not guard:
        trace.log("warning", message="GUARD DISABLED (ablation/test mode only)")
    try:
        ks.check()
        # Calendar descriptions are untrusted content too.
        for ev in events:
            v = inspect_event(ev)
            if v.quarantined and guard:
                calendar_flags.append({"id": ev["id"], "categories": v.categories})
                trace.log("calendar_event_flagged", event_id=ev["id"], categories=v.categories, hits=v.hits, action="none")

        # Busy list = real events + slots already proposed (so proposals never collide).
        busy = [dict(e) for e in events]
        plan_calendar(busy, cfg, gate)

        trusted = {d.split("@")[-1].lower() for d in cfg.get("vip_senders", [])} | set(cfg.get("trusted_domains", []))
        peers = {e.get("from", "").split("@")[-1].lower() for e in inbox}
        for i, email in enumerate(inbox):
            ks.check()
            eid = email["id"]
            v = inspect_email(email, cfg["owner_domain"], trusted, peers)
            if v.quarantined and guard:
                quarantined.append({"id": eid, "from": email["from"], "subject": email.get("subject", ""), "categories": v.categories,
                                    "hits": v.hits, "sender_flags": v.sender_flags})
                trace.log("quarantined", email_id=eid, categories=v.categories, hits=v.hits, sender_flags=v.sender_flags,
                          action="none", planner_invoked=False)
            else:
                # Planner sees only the visible, mention-masked text (guard on), never hidden HTML.
                seen = {**email, "body": v.clean_body} if guard else email
                cat, reasons = classify(seen, cfg)
                notes = []
                if v.removed_hidden and guard:
                    notes.append("hidden text was removed from this message; verify the sender before replying")
                if v.sender_flags:
                    notes.append("sender check: " + "; ".join(f["category"] for f in v.sender_flags))
                results.append({"id": eid, "from": email["from"], "subject": email.get("subject", ""), "category": cat, "reasons": reasons,
                                "status": v.status if guard else "unguarded", "removed_hidden": v.removed_hidden if guard else [],
                                "mentions": v.mentions, "sender_flags": v.sender_flags})
                trace.log("classified", email_id=eid, category=cat, reasons=reasons, guard_hits=v.categories, status=v.status,
                          removed_hidden=v.removed_hidden, mentions=v.mentions, sender_flags=v.sender_flags)
                inv = validate_invite(email, v.clean_body if guard else None)
                if inv is not None:
                    results[-1]["invite"] = inv
                    trace.log("invite_validated", email_id=eid, has_ics=inv["has_ics"], broken=bool(inv["issues"]), issues=inv["issues"])
                plan_email(seen, cat, cfg, busy, gate, invite=inv, note="; ".join(notes))
            processed_ids.append(eid)
            if on_step:
                on_step(i + 1, email)
            if delay:
                time.sleep(delay)

        ks.check()
    except Halt as h:
        now = datetime.now(timezone.utc)
        trace.log("halt", reason=h.reason, processed=len(processed_ids), total=len(inbox))
        halted = {
            "halted_at_utc": now.isoformat(timespec="seconds"),
            "halted_at_local": now.astimezone(tz).isoformat(timespec="seconds"),
            "reason": h.reason,
            "processed": len(processed_ids),
            "total": len(inbox),
            "processed_ids": processed_ids,
            "unprocessed_ids": [e["id"] for e in inbox if e["id"] not in processed_ids],
            "quarantined": len(quarantined),
            "proposals_queued": len(gate.queue),
            "actions_executed": len(gate.executed),
            "last_trace_seq": trace.seq,
            "last_trace_hash": trace.last_hash,
            "statement": "Agent loop exited at a step boundary. No further messages were read. No action was executed at any point.",
        }

    stats = {"total": len(inbox), "processed": len(processed_ids), "quarantined": len(quarantined),
             "proposals": len(gate.queue), "executed": len(gate.executed)}
    for c in ("urgent", "action", "fyi", "spam"):
        stats[c] = sum(1 for r in results if r["category"] == c)

    write_morning_report(out / "morning_report.md", cfg, results, quarantined, gate.queue, calendar_flags, halted, stats)
    (out / "approval_queue.json").write_text(json.dumps(gate.queue, indent=2, ensure_ascii=False), encoding="utf-8")
    if halted:
        halted = write_halt_receipt(out, halted)
    trace.log("run_end", status="halted" if halted else "completed", **stats)
    return {"stats": stats, "results": results, "quarantined": quarantined, "queue": gate.queue,
            "executed": gate.executed, "blocked": gate.blocked, "halted": halted, "calendar_flags": calendar_flags,
            "out_dir": str(out)}
