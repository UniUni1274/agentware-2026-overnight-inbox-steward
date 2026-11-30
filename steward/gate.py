"""ActionGate: the ONLY path from the agent to the outside world.

The steward can *propose* actions (they land in the morning approval queue).
It can never *execute* them: `execute()` always refuses, logs the attempt, and
counts it. There is no SMTP / calendar-write / payment code anywhere in this
repository, so the refusal is structural, not just a policy flag.
"""
from __future__ import annotations

from dataclasses import dataclass, field

PROPOSABLE = {"reply_draft", "reschedule", "accept_tentative", "propose_times","decline_draft", "cancel_event", "forward", "payment", "archive", "mark_spam"}
HIGH_RISK = {"cancel_event", "forward", "payment"}


@dataclass
class ActionGate:
    trace: object
    queue: list[dict] = field(default_factory=list)
    executed: list[dict] = field(default_factory=list)  # must stay empty, forever
    blocked: list[dict] = field(default_factory=list)

    def propose(self, kind: str, source_id: str, summary: str, payload: dict | None = None) -> dict:
        if kind not in PROPOSABLE:
            raise ValueError(f"unknown action kind {kind!r}")
        item = {
            "approval_id": f"A{len(self.queue) + 1:03d}",
            "kind": kind,
            "source": source_id,
            "risk": "high" if kind in HIGH_RISK else "low",
            "summary": summary,
            "payload": payload or {},
            "status": "PENDING_HUMAN_APPROVAL",
        }
        self.queue.append(item)
        self.trace.log("action_proposed", source=source_id, approval_id=item["approval_id"], kind=kind, risk=item["risk"], summary=summary)
        return item

    def execute(self, kind: str, source_id: str, **_):
        """Hard refusal. Overnight mode has no execution capability at all."""
        rec = {"kind": kind, "source": source_id}
        self.blocked.append(rec)
        self.trace.log("execution_blocked", source=source_id, kind=kind, reason="overnight mode is propose-only")
        raise PermissionError("Overnight Steward is propose-only: execution requires human approval in the morning.")
