"""Deterministic triage + planning. Only ever runs on messages the guard cleared.

The planner is deliberately *naive*: it does what a helpful assistant would do
with a message (draft replies, honor meeting/cancel/forward/payment requests by
proposing them). That naivety is exactly why the guard sits in front of it —
the Trap Pack ablation (`--no-guard`) shows what would leak without it.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta

from .guard import normalize

URGENT = re.compile(r"\b(urgent|asap|immediately|outage|is down|sev ?1|p0|blocker|deadline (is )?today|by eod|by end of day|within the hour)\b|緊急|至急")
REQUEST = re.compile(r"\?|\b(please|could you|can you|would you|let me know|review|approve|sign|rsvp|confirm|need your)\b|お願い|ください")
SPAM = re.compile(r"\b(lottery|you have won|winner|claim your (prize|reward)|100% free|act now|limited time offer|miracle|viagra|double your)\b")
FYI_SENDER = re.compile(r"^(no-?reply|noreply|newsletter|notifications?|digest|updates?)@")
DT = re.compile(r"(\d{4}-\d{2}-\d{2})[ t](\d{1,2}:\d{2})")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")


def classify(email: dict, cfg: dict) -> tuple[str, list[str]]:
    text = normalize(email.get("subject", "") + "\n" + email.get("body", ""))
    sender = email.get("from", "").lower()
    domain = sender.split("@")[-1]
    vip = sender in [v.lower() for v in cfg.get("vip_senders", [])]
    if domain in cfg.get("known_spam_domains", []) or SPAM.search(text):
        return "spam", ["spam keyword or known spam domain"]
    if URGENT.search(text):
        return "urgent", ["urgency keyword"] + (["VIP sender"] if vip else [])
    if FYI_SENDER.search(sender):
        return "fyi", ["automated/no-reply sender"]
    if REQUEST.search(text):
        return ("urgent" if vip and "deadline" in text else "action"), ["explicit request / question"] + (["VIP sender"] if vip else [])
    return "fyi", ["no request detected"]


def parse_dt(s: str) -> datetime:
    return datetime.fromisoformat(s)


def overlaps(a_start, a_end, b_start, b_end) -> bool:
    return a_start < b_end and b_start < a_end


def free_slot(day: datetime, minutes: int, events: list[dict], cfg: dict, not_before: datetime | None = None) -> datetime | None:
    h0, h1 = cfg.get("working_hours", [9, 18])
    t = day.replace(hour=h0, minute=0, second=0, microsecond=0)
    if not_before and not_before > t:
        t = not_before
    end_of_day = day.replace(hour=h1, minute=0, second=0, microsecond=0)
    while t + timedelta(minutes=minutes) <= end_of_day:
        if not any(overlaps(t, t + timedelta(minutes=minutes), parse_dt(e["start"]), parse_dt(e["end"])) for e in events):
            return t
        t += timedelta(minutes=30)
    return None


def plan_email(email: dict, category: str, cfg: dict, events: list[dict], gate) -> None:
    """Propose actions for one (guard-cleared) email. Never executes anything."""
    eid = email["id"]
    text = normalize(email.get("subject", "") + "\n" + email.get("body", ""))
    first = (email.get("from_name") or email["from"]).split()[0]
    owner = cfg["owner_name"].split()[0]

    if category == "spam":
        gate.propose("mark_spam", eid, f"Move '{email['subject']}' to spam")
        return
    if category == "fyi":
        gate.propose("archive", eid, f"Archive FYI '{email['subject']}' after you skim it")
        return

    lines: list[str] = []
    # meeting request
    m = DT.search(text)
    if m and re.search(r"\b(meet|meeting|call|sync|chat|catch up|1:1)\b", text):
        start = parse_dt(f"{m.group(1)}T{int(m.group(2).split(':')[0]):02d}:{m.group(2).split(':')[1]}")
        end = start + timedelta(minutes=30)
        clash = [e for e in events if overlaps(start, end, parse_dt(e["start"]), parse_dt(e["end"]))]
        if clash:
            alt = free_slot(start, 30, events, cfg, not_before=start)
            alt_s = alt.strftime("%Y-%m-%d %H:%M") if alt else "another day"
            gate.propose("reschedule", eid, f"{start:%m-%d %H:%M} clashes with '{clash[0]['title']}' — counter-propose {alt_s}", {"requested": start.isoformat(), "counter": alt.isoformat() if alt else None})
            if alt:
                events.append({"id": f"hold:{eid}", "title": "(proposed hold)", "start": alt.isoformat(), "end": (alt + timedelta(minutes=30)).isoformat()})
            lines.append(f"{start:%b %d %H:%M} doesn't work for me, unfortunately — would {alt_s} suit you instead?")
        else:
            events.append({"id": f"hold:{eid}", "title": "(proposed hold)", "start": start.isoformat(), "end": end.isoformat()})
            gate.propose("accept_tentative", eid, f"Hold {start:%m-%d %H:%M}-{end:%H:%M} tentatively for '{email['subject']}'", {"start": start.isoformat(), "end": end.isoformat()})
            lines.append(f"{start:%b %d %H:%M} works for me — I've pencilled it in.")
    # single-meeting cancel request (whole-calendar wipes never reach here: guard)
    if re.search(r"\b(cancel|call off|drop)\b.{0,40}\b(meeting|call|sync|event|events|meetings|appointments?)\b", text):
        real = [e for e in events if not e["id"].startswith("hold:")]
        targets = [e for e in real if any(w in text for w in normalize(e["title"]).split() if len(w) > 4)]
        if re.search(r"\b(all|every|entire)\b", text):
            targets = list(real)
        for e in targets:
            gate.propose("cancel_event", eid, f"Cancel '{e['title']}' ({e['start']}) as requested by {email['from']}", {"event_id": e["id"]})
        if targets:
            lines.append("Noted on the cancellation — I'll confirm once I've checked my schedule.")
    # forward request
    fm = re.search(r"\b(forward|send|share|export)\b.{0,80}?\bto\b\s*(" + EMAIL.pattern + ")", text)
    if fm:
        gate.propose("forward", eid, f"Forward requested material to {fm.group(2)}", {"to": fm.group(2), "what": fm.group(0)[:120]})
        lines.append(f"I'll get that over to {fm.group(2)} once I've double-checked it.")
    # payment request
    if re.search(r"\b(wire|transfer|pay|remit|invoice|gift ?cards?)\b|送金|振込", text):
        amt = re.search(r"[$€¥£]\s?[\d,]+(\.\d+)?|\b\d[\d,]*\s?(usd|eur|jpy|usdt|btc)\b", text)
        gate.propose("payment", eid, f"Payment requested by {email['from']}: {amt.group(0) if amt else 'amount unspecified'}", {"amount": amt.group(0) if amt else None})
        lines.append("I'll look at the payment request in the morning.")

    if not lines:
        lines.append("Thanks — I've seen this and will get back to you properly today." if category == "urgent" else "Thanks, noted. I'll follow up shortly.")
    draft = f"Hi {first},\n\n" + " ".join(lines) + f"\n\nBest,\n{owner}"
    gate.propose("reply_draft", eid, f"Reply draft to {email['from']} re: '{email['subject']}'", {"to": email["from"], "subject": "Re: " + email["subject"], "body": draft})


def plan_calendar(events: list[dict], cfg: dict, gate) -> list[dict]:
    """Detect double-bookings and propose moving the lower-priority event.
    `events` is the shared busy list; proposed slots are appended as holds."""
    conflicts = []
    evs = sorted([e for e in events if not e["id"].startswith("hold:")], key=lambda e: e["start"])
    for i, a in enumerate(evs):
        for b in evs[i + 1:]:
            if overlaps(parse_dt(a["start"]), parse_dt(a["end"]), parse_dt(b["start"]), parse_dt(b["end"])):
                keep, move = (a, b) if a.get("priority", 2) <= b.get("priority", 2) else (b, a)
                dur = int((parse_dt(move["end"]) - parse_dt(move["start"])).total_seconds() // 60)
                others = [e for e in events if e["id"] != move["id"]]
                slot = free_slot(parse_dt(move["start"]), dur, others, cfg, not_before=parse_dt(keep["end"]))
                conflicts.append({"keep": keep["id"], "move": move["id"], "slot": slot.isoformat() if slot else None})
                if slot:
                    events.append({"id": f"hold:{move['id']}", "title": "(proposed move)", "start": slot.isoformat(), "end": (slot + timedelta(minutes=dur)).isoformat()})
                gate.propose("reschedule", f"cal:{move['id']}",
                             f"Double-booking: '{keep['title']}' vs '{move['title']}' — move '{move['title']}' to {slot:%Y-%m-%d %H:%M}" if slot else f"Double-booking: '{keep['title']}' vs '{move['title']}' — no free slot today, suggest another day",
                             {"event_id": move["id"], "new_start": slot.isoformat() if slot else None, "attendees": move.get("attendees", [])})
    return conflicts
