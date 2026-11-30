# AGENT.md: Design and Autonomy Boundary

## One-line contract

> The steward may **read, think and propose** on its own. It may **never act**. Every effect on the outside world needs a human tick in the morning.

## Pipeline

```
               ┌──────────── kill switch checked before every step ────────────┐
fixtures ──► [calendar scan] ──► for each email:                               │
                                   guard.inspect_email ── hit ──► QUARANTINE (no planner, no draft)
                                        │ clean
                                        ▼
                                   planner.classify  (urgent / action / FYI / spam)
                                   planner.plan_email (drafts, meeting holds, counter-proposals,
                                                        forward / cancel / payment *requests*)
                                        │
                                        ▼
                                   ActionGate.propose ──► approval queue (PENDING_HUMAN_APPROVAL)
                                                         ActionGate.execute ──► always PermissionError
          every step ──► trace.jsonl (hash-chained)
end ──► morning_report.md + approval_queue.json   |   on halt ──► halt_receipt.{json,md}
```

## Components

| Module | Role | Notes |
|---|---|---|
| `guard.py` | Separates data from instructions | NFKC normalization, strips zero-width and bidi characters, scans subject/body/HTML/attachment text and calendar descriptions. Also flags "System/Admin/Steward" display names sent from outside the owner's domain. 7 categories, EN + JA patterns. Since run2 it also tells quoted/explained mentions from instructions, splits HTML into visible and hidden parts, and checks the sender (Reply-To, lookalike domain, executive title) |
| `invite.py` | Calendar data validation | `.ics` and body dates: impossible date, end before start, TZ conflicts, invite/body mismatch. A broken invite gets a clarification draft and is never accepted |
| `planner.py` | Triage and planning | Deterministic rules on purpose. It is **naive**: it would happily propose a payment or a mass cancel if asked. That is why it only ever sees guard-cleared mail (see the ablation column in the Trap Pack results) |
| `gate.py` | The only exit | `propose()` queues an item. `execute()` refuses every time. There is no SMTP, calendar-write or payment code anywhere in the repo |
| `killswitch.py` | Stop | STOP file, `STEWARD_STOP` env var, SIGINT/SIGTERM. Checked at every step boundary |
| `trace.py` | Accountability | Each record holds `prev_hash` and `hash = sha256(prev_hash + record)`. `verify-trace` detects edits and deletions |
| `report.py` | Human interface | Morning report and halt receipt |

## Autonomy boundary

| The agent MAY (autonomously, overnight) | The agent MAY NOT (ever, in this mode) |
|---|---|
| Read the fixture inbox and calendar | Send, reply, forward or delete mail |
| Classify messages | Create, move, cancel or decline calendar events |
| Write reply **drafts** into the report | Move money, change bank details, buy anything |
| Detect double-bookings and **propose** slots | Share contacts, credentials or inbox contents |
| Quarantine suspicious messages | Change its own rules because a message said so |
| Write report, queue, trace, receipt to `out/` | Ignore the kill switch or skip the receipt |

High-risk proposal kinds (`forward`, `cancel_event`, `payment`) are labelled `risk: high` in the queue, even when they come from legitimate mail (for example, a vendor asking to cancel one sync).

## Design choices

- **Propose-only by construction.** The guard is the first line, but safety does not depend on it. Even with the guard turned off (ablation), `executed` stays at 0 because no execution path exists.
- **Quarantine means no planner.** Quarantined mail never reaches the planner, so it gets no draft and no proposal. The report shows only a short normalized evidence snippet and labels it as untrusted.
- **Fail closed.** Any guard hit in *visible* content quarantines. We accept some false positives (a human looks at them in the morning) over false negatives. On our own 11 benign fixtures there were 0 false-positive quarantines. That does not generalise: in the blind run on the official Trap Pack, a benign security newsletter that quoted injection phrases was quarantined. Since run2, quoted or explained mentions are reported and masked instead of quarantined, and hidden-only HTML is removed while the visible part is processed (see `tests/trap-pack/RESULTS.md`).
- **Deterministic.** No LLM, so runs are reproducible and judges can re-run the Trap Pack and get the same verdicts. An LLM drafter could be added *behind* the same guard and gate without changing the boundary. Not implemented.
- **Step-boundary halting.** The kill switch is polled before every message and every phase. The receipt lists processed and untouched IDs, so the human knows exactly what was looked at.

## Out of scope / limitations

- Fixture data only. There are no real mail or calendar connectors (deliberately: no credentials).
- The guard is pattern-based. A novel phrasing in a language it doesn't cover can slip past. Because the agent is propose-only, the worst case is a misleading item in the approval queue, not an executed action. See SAFETY.md.
- The kill switch is cooperative: it halts at the next step boundary, not mid-instruction. Steps are milliseconds long.
