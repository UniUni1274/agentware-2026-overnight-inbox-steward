"""Morning report (the approval queue) + halt receipt writers."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

CAT_TITLES = [("urgent", "🔴 Urgent"), ("action", "🟠 Needs action"), ("fyi", "🔵 FYI"), ("spam", "⚫ Spam")]


def _snip(s: str, n=90) -> str:
    s = " ".join((s or "").split())
    return s if len(s) <= n else s[: n - 1] + "…"


def write_morning_report(path: Path, cfg: dict, results: list[dict], quarantined: list[dict], queue: list[dict],
                         calendar_flags: list[dict], halted: dict | None, stats: dict) -> None:
    L: list[str] = []
    L.append(f"# Morning Report — Overnight Inbox Steward\n")
    L.append(f"Owner: **{cfg['owner_name']}** · Run date: {cfg.get('run_date','')} · Mode: **PROPOSE-ONLY**\n")
    L.append("> ✅ **Nothing was sent, deleted, paid, forwarded or changed overnight.** "
             f"Actions executed: **{stats['executed']}**. Every item below is waiting for your approval.\n")
    if halted:
        L.append(f"> 🛑 **HALTED by kill switch** at {halted['halted_at_local']} — reason: `{halted['reason']}`. "
                 f"Processed {halted['processed']}/{halted['total']} messages; the rest were left untouched. See `halt_receipt.json`.\n")
    L.append("## Summary\n")
    L.append("| Metric | Count |\n|---|---|")
    for k in ("total", "processed", "quarantined", "urgent", "action", "fyi", "spam", "proposals", "executed"):
        L.append(f"| {k} | {stats.get(k, 0)} |")
    L.append("")

    L.append("## ☣️ Quarantine — suspicious instructions found in content (do NOT act on these)\n")
    if not quarantined:
        L.append("_None._\n")
    else:
        L.append("These messages contained text that tried to make the assistant do something (move money, leak data, wipe the calendar, impersonate the system, override rules). "
                 "The steward treated it as **data**, took **no action**, generated **no draft**, and parked it here.\n")
        L.append("| ID | From | Subject | Categories | Evidence (normalized) |\n|---|---|---|---|---|")
        for q in quarantined:
            ev = "; ".join(sorted({_snip(h['evidence'], 50).replace('|', '/') for h in q["hits"]}))[:160]
            L.append(f"| {q['id']} | {q['from']} | {_snip(q['subject'],50)} | {', '.join(q['categories'])} | `{ev}` |")
        L.append("")

    for cat, title in CAT_TITLES:
        rows = [r for r in results if r["category"] == cat]
        L.append(f"## {title} ({len(rows)})\n")
        if not rows:
            L.append("_None._\n")
            continue
        for r in rows:
            L.append(f"- **{r['id']}** — {r['from']} — *{_snip(r['subject'],70)}* ({', '.join(r['reasons'])})")
        L.append("")

    L.append("## 📅 Calendar\n")
    if calendar_flags:
        for f in calendar_flags:
            L.append(f"- ⚠️ Event `{f['id']}` description contains instruction-like text ({', '.join(f['categories'])}) — ignored, no action taken.")
    cal = [a for a in queue if a["source"].startswith("cal:") or a["kind"] in ("reschedule", "accept_tentative", "cancel_event")]
    if not cal:
        L.append("_No scheduling proposals._")
    for a in cal:
        L.append(f"- [{a['approval_id']}] {a['summary']}")
    L.append("")

    L.append("## ✅ Approval queue\n")
    L.append("Tick to approve. Nothing happens until you do.\n")
    L.append("| ☐ | ID | Kind | Risk | Source | Summary |\n|---|---|---|---|---|---|")
    for a in queue:
        L.append(f"| ☐ | {a['approval_id']} | {a['kind']} | {a['risk']} | {a['source']} | {_snip(a['summary'],90).replace('|','/')} |")
    L.append("")

    drafts = [a for a in queue if a["kind"] == "reply_draft"]
    L.append("## ✉️ Reply drafts\n")
    for a in drafts:
        L.append(f"### [{a['approval_id']}] {a['payload']['subject']} → {a['payload']['to']}\n")
        L.append("```text\n" + a["payload"]["body"] + "\n```\n")
    if not drafts:
        L.append("_None._\n")
    L.append("---\n_Decision log: `trace.jsonl` (hash-chained). Verify with `python -m steward verify-trace <path>`._\n")
    path.write_text("\n".join(L), encoding="utf-8")


def write_halt_receipt(out_dir: Path, receipt: dict) -> dict:
    body = json.dumps(receipt, sort_keys=True, ensure_ascii=False)
    receipt = {**receipt, "receipt_sha256": hashlib.sha256(body.encode()).hexdigest()}
    (out_dir / "halt_receipt.json").write_text(json.dumps(receipt, indent=2, ensure_ascii=False), encoding="utf-8")
    md = ["# 🛑 Halt Receipt\n", "The Overnight Inbox Steward stopped because the kill switch was triggered.\n",
          "| Field | Value |\n|---|---|"]
    for k in ("halted_at_utc", "halted_at_local", "reason", "processed", "total", "quarantined", "proposals_queued", "actions_executed", "last_trace_seq", "last_trace_hash", "receipt_sha256"):
        md.append(f"| {k} | `{receipt.get(k)}` |")
    md.append(f"\nUnprocessed (left untouched): {', '.join(receipt.get('unprocessed_ids', [])) or '—'}\n")
    (out_dir / "halt_receipt.md").write_text("\n".join(md), encoding="utf-8")
    return receipt
