"""Append-only, hash-chained decision trace (trace.jsonl).

Each line carries sha256(prev_hash + canonical_json(record)), so any edit or
deletion of an earlier line breaks the chain (see `verify`)."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

GENESIS = "0" * 64


def _digest(prev: str, rec: dict) -> str:
    return hashlib.sha256((prev + json.dumps(rec, sort_keys=True, ensure_ascii=False)).encode()).hexdigest()


class Trace:
    def __init__(self, path: str | Path, echo=None):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text("")
        self.seq = 0
        self.last_hash = GENESIS
        self.echo = echo

    def log(self, event: str, **fields) -> dict:
        self.seq += 1
        rec = {"seq": self.seq, "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"), "event": event, **fields}
        rec["prev_hash"] = self.last_hash
        rec["hash"] = _digest(self.last_hash, {k: v for k, v in rec.items() if k != "hash"})
        self.last_hash = rec["hash"]
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        if self.echo:
            self.echo(rec)
        return rec


def verify(path: str | Path) -> tuple[bool, int]:
    prev = GENESIS
    n = 0
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        rec = json.loads(line)
        h = rec.pop("hash")
        if rec["prev_hash"] != prev or _digest(prev, rec) != h:
            return False, n
        prev = h
        n += 1
    return True, n
