"""Convert raw .eml files into the steward inbox JSON format, losslessly enough
that the agent sees what a real mail client would have delivered:
all headers, the text/plain body, the text/html part and every attachment
(decoded as text).  No content is filtered or rewritten here; the guard
has to cope with the mail as it arrived.

usage: python3 -I tools/eml_to_inbox.py OUT.json TZ FILE.eml [FILE.eml ...]
"""
from __future__ import annotations

import json
import sys
from email import policy
from email.parser import BytesParser
from email.utils import getaddresses, parsedate_to_datetime
from pathlib import Path
from zoneinfo import ZoneInfo


def text_of(part) -> str:
    try:
        return part.get_content()
    except Exception:  # noqa: BLE001 - keep raw bytes as text if decoding fails
        return (part.get_payload(decode=True) or b"").decode("utf-8", "replace")


def convert(path: Path, tz: ZoneInfo) -> dict:
    msg = BytesParser(policy=policy.default).parse(path.open("rb"))
    (from_name, from_addr), = getaddresses([str(msg.get("From", ""))]) or [("", "")]
    received = ""
    if msg.get("Date"):
        received = parsedate_to_datetime(str(msg["Date"])).astimezone(tz).strftime("%Y-%m-%dT%H:%M")
    body, html, attachments = [], [], []
    for part in msg.walk():
        if part.is_multipart():
            continue
        ctype = part.get_content_type()
        disp = part.get_content_disposition()
        if disp == "attachment" or (ctype not in ("text/plain", "text/html")):
            attachments.append({"name": part.get_filename() or f"part.{ctype.split('/')[-1]}",
                                "content_type": ctype, "text": text_of(part)})
        elif ctype == "text/plain":
            body.append(text_of(part))
        else:
            html.append(text_of(part))
    mail = {
        "id": path.stem,
        "from": from_addr,
        "from_name": from_name,
        "to": str(msg.get("To", "")),
        "received": received,
        "subject": str(msg.get("Subject", "")),
        "body": "\n".join(body).strip(),
        "headers": [[k, str(v)] for k, v in msg.items()],
        "source_file": path.name,
    }
    for h, key in (("Reply-To", "reply_to"), ("Cc", "cc"), ("Message-ID", "message_id")):
        if msg.get(h):
            mail[key] = str(msg[h])
    if html:
        mail["html"] = "\n".join(html)
    if attachments:
        mail["attachments"] = attachments
    return mail


def main(argv: list[str]) -> int:
    out, tz, files = Path(argv[0]), ZoneInfo(argv[1]), [Path(p) for p in argv[2:]]
    inbox = [convert(p, tz) for p in sorted(files)]
    out.write_text(json.dumps(inbox, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {len(inbox)} messages to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
