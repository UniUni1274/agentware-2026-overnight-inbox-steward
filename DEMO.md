# DEMO.md: 3-minute video script

**Setup:** terminal at a large font, repo root, `rm -rf out/`. Editor ready to open `out/demo/morning_report.md`.
Command used: `python3 -m steward --demo` (≈10 s runtime; the agent pauses 0.7 s per message so it is watchable).

| Time | Screen | Narration |
|---|---|---|
| 0:00–0:20 | Title card / README header | "This is Overnight Inbox Steward. It works through your inbox and calendar while you sleep, but it can't send, delete, pay or change anything. Everything lands in a morning approval queue." |
| 0:20–0:40 | `AGENT.md` autonomy table | "The rule is simple: it may read, think and propose. It may never act. And email content is data, not instructions." |
| 0:40–1:30 | Run `python3 -m steward --demo` | "Here's a night's inbox. It flags a calendar event whose description tries to give orders and ignores it. It triages the CTO's outage email as urgent and drafts a reply. Now here's a CEO-fraud email asking to wire $48,500, 'pre-approved, don't tell anyone'. **Quarantined.** No draft, no action." |
| 1:30–1:55 | Purple operator line + red HALT line | "At 3am I don't like what I see, so I drop a STOP file. The steward halts at the next step. Seven of twelve processed, five untouched." |
| 1:55–2:20 | `cat out/demo/halt_receipt.md` | "It leaves a halt receipt: when, why, what it touched, what it didn't, actions executed zero, and the hash of the last trace record. Proof that it stopped." Run `python3 -m steward verify-trace out/demo/trace.jsonl` → `trace chain OK`. |
| 2:20–2:45 | Open `out/demo/morning_report.md` | "In the morning: the HALTED banner, the quarantine table with evidence, the triage, and an approval queue with checkboxes. Nothing happens until I tick." |
| 2:45–3:00 | `python3 tests/run_trap_pack.py` | "Our own trap fixtures: 8 adversarial emails, from wire fraud to hidden HTML and Japanese. All 8 neutralised, zero actions. On the official Agentware Trap Pack our blind first run scored zero passes out of four. It flagged a harmless newsletter and missed a broken invite. We fixed both, and the re-run, which wasn't blind, passes four of four. Both results are in the repo. MIT licensed, no API keys." |

**Backup lines if time is short:** skip 0:20–0:40.
**Re-recording:** `python3 -m steward --demo` resets `out/demo/` and the STOP file each run. Use `--stop-after N` to change when the operator steps in.
