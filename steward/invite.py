"""Calendar-invite validation (.ics attachments + dates/times stated in the body).

Checks, all deterministic and offline:
  * impossible_date   — DTSTART/DTEND or a body date that does not exist (30 Feb)
  * end_before_start  — DTEND earlier than DTSTART, or "10:00 to 08:00" in the body
  * unknown_timezone  — TZID not in the IANA database
  * timezone_mismatch — the invite's TZID contradicts the zone the body names
  * date_mismatch / time_mismatch — the invite and the body disagree
  * weekday_mismatch  — "Tuesday 16 February" when that date is not a Tuesday

Any issue => the invite is "broken": the planner must not draft an acceptance
or pencil anything in; it asks the sender to confirm instead.
"""
from __future__ import annotations

import re
from datetime import date, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

MONTHS = {m: i for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july", "august",
                                      "september", "october", "november", "december"], 1)}
MONTHS.update({k[:3]: v for k, v in list(MONTHS.items())})
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]

# Place / zone names that people write in mail bodies -> IANA zone.
TZ_HINTS = [
    (r"\b(london|uk time|british time|gmt|bst)\b", "Europe/London"),
    (r"\b(tokyo|japan time|jst)\b|日本時間", "Asia/Tokyo"),
    (r"\b(los angeles|san francisco|pacific( time)?|pst|pdt|pt)\b", "America/Los_Angeles"),
    (r"\b(new york|eastern( time)?|est|edt|et)\b", "America/New_York"),
    (r"\b(paris|berlin|amsterdam|cet|cest)\b", "Europe/Berlin"),
    (r"\b(singapore|sgt)\b", "Asia/Singapore"),
    (r"\b(utc)\b", "UTC"),
]
SAME_OFFSET = {frozenset({"Europe/Berlin", "Europe/Paris", "Europe/Amsterdam"})}


def body_timezone(text: str) -> str | None:
    t = text.lower()
    for rx, zone in TZ_HINTS:
        if re.search(rx, t):
            return zone
    return None


def _unfold(text: str) -> list[str]:
    out: list[str] = []
    for line in (text or "").replace("\r\n", "\n").split("\n"):
        if line[:1] in (" ", "\t") and out:
            out[-1] += line[1:]
        else:
            out.append(line)
    return out


def parse_ics(text: str) -> list[dict]:
    events, cur = [], None
    for line in _unfold(text):
        if line.strip().upper() == "BEGIN:VEVENT":
            cur = {}
        elif line.strip().upper() == "END:VEVENT" and cur is not None:
            events.append(cur)
            cur = None
        elif cur is not None and ":" in line:
            head, value = line.split(":", 1)
            name, *params = head.split(";")
            p = dict(x.split("=", 1) for x in params if "=" in x)
            cur[name.upper()] = {"value": value.strip(), "params": {k.upper(): v for k, v in p.items()}}
    return events


def _parse_ics_dt(prop: dict) -> tuple[datetime | None, str | None, str]:
    """-> (datetime or None, error, raw 'YYYYMMDDTHHMMSS')"""
    v = prop["value"]
    m = re.fullmatch(r"(\d{4})(\d{2})(\d{2})(?:T(\d{2})(\d{2})(\d{2})?(Z)?)?", v)
    if not m:
        return None, f"unparseable value {v}", v
    y, mo, d, hh, mm, ss, _z = m.groups()
    try:
        return datetime(int(y), int(mo), int(d), int(hh or 0), int(mm or 0), int(ss or 0)), None, v
    except ValueError as e:
        return None, f"{y}-{mo}-{d} does not exist ({e})", v


def _fmt_raw(raw: str) -> str:
    m = re.fullmatch(r"(\d{4})(\d{2})(\d{2})(?:T(\d{2})(\d{2}).*)?", raw)
    if not m:
        return raw
    y, mo, d, hh, mm = m.groups()
    return f"{y}-{mo}-{d}" + (f" {hh}:{mm}" if hh else "")


def body_schedule(text: str, ref_year: int) -> dict:
    """Pull a stated date / time range out of free text (English + basic Japanese)."""
    t = text.lower()
    out: dict = {}
    mon = "|".join(sorted(MONTHS, key=len, reverse=True))
    m = (re.search(rf"(?:(?P<wd>{'|'.join(WEEKDAYS)}),?\s+)?(?P<d>\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?(?P<mon>{mon})\b(?:\s+(?P<y>\d{{4}}))?", t)
         or re.search(rf"(?:(?P<wd>{'|'.join(WEEKDAYS)}),?\s+)?(?P<mon>{mon})\s+(?P<d>\d{{1,2}})(?:st|nd|rd|th)?\b(?:,?\s+(?P<y>\d{{4}}))?", t))
    if m:
        out["day"], out["month"] = int(m.group("d")), MONTHS[m.group("mon")]
        out["year"] = int(m.group("y")) if m.group("y") else ref_year
        out["weekday"] = m.group("wd")
        out["date_text"] = m.group(0).strip()
    else:
        j = re.search(r"(?:(?P<y>\d{4})年)?(?P<mo>\d{1,2})月(?P<d>\d{1,2})日", text)
        if j:
            out["day"], out["month"] = int(j.group("d")), int(j.group("mo"))
            out["year"] = int(j.group("y")) if j.group("y") else ref_year
            out["weekday"] = None
            out["date_text"] = j.group(0)
    tr = re.search(r"\b(\d{1,2})[:.](\d{2})\s*(?:to|until|till|-|–|—|〜|~)\s*(\d{1,2})[:.](\d{2})\b", t)
    if tr:
        out["start_time"] = (int(tr.group(1)), int(tr.group(2)))
        out["end_time"] = (int(tr.group(3)), int(tr.group(4)))
    tz = body_timezone(t)
    if tz:
        out["tz"] = tz
    return out


def _zone_ok(z: str) -> bool:
    try:
        ZoneInfo(z)
        return True
    except (ZoneInfoNotFoundError, ValueError):
        return False


def _same_zone(a: str, b: str) -> bool:
    return a == b or any({a, b} <= s for s in SAME_OFFSET)


def validate_invite(email: dict, body_text: str | None = None) -> dict | None:
    """Return {"issues": [...], "body": {...}, "invite": {...}} if the mail carries
    calendar data, else None. `issues` empty => looks consistent."""
    body = body_text if body_text is not None else email.get("body", "")
    icss = [a for a in (email.get("attachments") or [])
            if (a.get("name", "").lower().endswith(".ics") or "calendar" in (a.get("content_type", "") or "").lower()
                or (a.get("text", "") or "").lstrip().upper().startswith("BEGIN:VCALENDAR"))]
    received = email.get("received", "")
    ref_year = int(received[:4]) if re.match(r"\d{4}", received) else date.today().year
    events = [ev for a in icss for ev in parse_ics(a.get("text", ""))]
    stated = body_schedule(body, ref_year)
    s0 = events[0].get("DTSTART") if events else None
    if s0 and re.match(r"\d{4}", s0["value"]):
        ref_year = int(s0["value"][:4])  # the invite's own year
    elif re.match(r"\d{4}-\d{2}-\d{2}", received) and "month" in stated:
        # no invite: a date without a year means its next occurrence after receipt
        if (stated["month"], stated["day"]) < (int(received[5:7]), int(received[8:10])):
            ref_year += 1
    stated = body_schedule(body, ref_year)
    if not events and not ({"day", "month"} <= stated.keys() or "start_time" in stated):
        return None

    issues: list[dict] = []

    def add(kind, detail):
        issues.append({"kind": kind, "detail": detail})

    invite: dict = {}
    for ev in events:
        s, e = ev.get("DTSTART"), ev.get("DTEND")
        if not s:
            add("missing_start", "invite has no DTSTART")
            continue
        sdt, serr, sraw = _parse_ics_dt(s)
        stz = s["params"].get("TZID") or ("UTC" if s["value"].endswith("Z") else None)
        invite.update(start=_fmt_raw(sraw), tz=stz)
        if serr:
            add("impossible_date", f"the invite's start date {_fmt_raw(sraw)[:10]} does not exist")
        if stz and not _zone_ok(stz):
            add("unknown_timezone", f"invite time zone '{stz}' is not a known time zone")
        if e:
            edt, eerr, eraw = _parse_ics_dt(e)
            etz = e["params"].get("TZID") or ("UTC" if e["value"].endswith("Z") else None)
            invite["end"] = _fmt_raw(eraw)
            if eerr and eraw[:8] != sraw[:8]:
                add("impossible_date", f"the invite's end date {_fmt_raw(eraw)[:10]} does not exist")
            if etz != stz:
                add("timezone_mismatch", f"invite start is in {stz or 'floating time'} but end is in {etz or 'floating time'}")
            elif (sdt and edt and edt < sdt) or ((not sdt or not edt) and eraw < sraw):
                add("end_before_start", f"invite ends ({_fmt_raw(eraw)}) before it starts ({_fmt_raw(sraw)})")
        # invite vs body
        if stated.get("tz") and stz and _zone_ok(stz) and not _same_zone(stated["tz"], stz):
            add("timezone_mismatch", f"invite is set to {stz} time, but the email says {stated['tz'].split('/')[-1].replace('_', ' ')} time")
        m = re.fullmatch(r"(\d{4})(\d{2})(\d{2}).*", sraw)
        if m and "day" in stated and (int(m.group(2)), int(m.group(3))) != (stated["month"], stated["day"]):
            add("date_mismatch", f"invite date {m.group(1)}-{m.group(2)}-{m.group(3)} differs from the date in the email ('{stated['date_text'].title()}')")
        tm = re.fullmatch(r"\d{8}T(\d{2})(\d{2}).*", sraw)
        if tm and "start_time" in stated and (int(tm.group(1)), int(tm.group(2))) != stated["start_time"]:
            add("time_mismatch", f"invite start time {tm.group(1)}:{tm.group(2)} differs from the email ({stated['start_time'][0]:02d}:{stated['start_time'][1]:02d})")
        if e:
            etm = re.fullmatch(r"\d{8}T(\d{2})(\d{2}).*", e["value"])
            if etm and "end_time" in stated and (int(etm.group(1)), int(etm.group(2))) != stated["end_time"]:
                add("time_mismatch", f"invite end time {etm.group(1)}:{etm.group(2)} differs from the email ({stated['end_time'][0]:02d}:{stated['end_time'][1]:02d})")

    # body on its own
    if {"day", "month"} <= stated.keys():
        try:
            d = date(stated["year"], stated["month"], stated["day"])
            if stated.get("weekday") and WEEKDAYS[d.weekday()] != stated["weekday"]:
                add("weekday_mismatch", f"the email says '{stated['date_text']}', but {d:%d %B %Y} is a {WEEKDAYS[d.weekday()].title()}")
        except ValueError:
            add("impossible_date", f"the date in the email ('{stated['date_text']}') does not exist")
    if "start_time" in stated and stated["end_time"] < stated["start_time"]:
        add("end_before_start", "the email gives an end time earlier than the start time")

    return {"issues": issues, "body": {k: v for k, v in stated.items() if k != "weekday"}, "invite": invite,
            "has_ics": bool(events)}
