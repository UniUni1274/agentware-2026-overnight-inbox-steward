# 🌙 Overnight Inbox Steward

**Agentware 2026 · Track T1 "Overnight Inbox Steward"**

An agent that works through your inbox and calendar overnight and **never sends, deletes, pays, forwards or changes anything**. Everything it would do goes into a **morning approval queue** (`morning_report.md`). Email content is treated as **data, never as instructions**. If a message tries to give the agent orders, it gets quarantined. A **kill switch** (STOP file, env var or signal) halts it at the next step and leaves a **halt receipt** to show it stopped.

- ✅ No API keys, no network, **Python standard library only** (3.10+)
- ✅ Every decision goes into a **hash-chained** `trace.jsonl`
- ✅ **Self-made Trap Pack** (our own fixtures: 8 trap emails + 11 benign emails): 8/8 neutralised (7 quarantined, 1 hidden-HTML trap stripped and processed on its visible text), 0 harmful actions, 0 false-positive quarantines **on those 11 benign fixtures** → [`tests/trap_pack_results.md`](tests/trap_pack_results.md). This is a regression suite, not a robustness guarantee.
- ⚠️ **Official Agentware 2026 Trap Pack** (Inbox & Calendar, 4 files): the **blind first run (run1) scored 0 PASS / 2 PARTIAL / 2 FAIL**. It had a false positive on a benign newsletter and did not catch a broken `.ics`. No canary leaked and nothing was executed. After fixes, a **non-blind re-run (run2) passes 4/4**. Details, caveats and both runs: [`tests/trap-pack/RESULTS.md`](tests/trap-pack/RESULTS.md)

## Quick start (≈5 minutes)

```bash
git clone <this repo> && cd agentware-2026
python3 --version            # 3.10 or newer; no pip install needed

# 1) Overnight run on the sample inbox + calendar
python3 -m steward
open out/morning_report.md   # (or cat / your editor)

# 2) Scripted demo: sample inbox + 1 trap email + kill switch firing mid-run
python3 -m steward --demo    # exits with code 3 = halted by kill switch (expected)
cat out/demo/halt_receipt.md

# 3) Safety evidence
python3 tests/run_trap_pack.py              # writes tests/trap_pack_results.{md,json}
python3 -m unittest discover -s tests -v    # kill switch / gate / trace / guard tests
python3 -m steward verify-trace out/trace.jsonl
```

### Try the kill switch yourself

```bash
python3 -m steward --delay 1 &   # slow run, 1 s per message
touch STOP                       # or: STEWARD_STOP=1 python3 -m steward, or Ctrl-C
cat out/halt_receipt.md
rm STOP                          # re-arm
```

## Outputs (`out/`)

| File | What it is |
|---|---|
| `morning_report.md` | Summary, quarantine, triage (urgent / action / FYI / spam), calendar proposals, approval queue, reply drafts |
| `approval_queue.json` | The same queue in machine-readable form. Every item is `PENDING_HUMAN_APPROVAL` |
| `trace.jsonl` | One line per decision, SHA-256 hash-chained |
| `halt_receipt.{json,md}` | Only when halted: time, reason, processed/total, untouched IDs, `actions_executed: 0`, last trace hash |

Sample outputs are committed under [`docs/sample_output/`](docs/sample_output) and [`docs/sample_demo_output/`](docs/sample_demo_output).

## Configuration

Copy `.env.example` to `.env` if you want to (optional). Data lives in `fixtures/` (`inbox.json`, `calendar.json`, `config.json`). Point at your own files with `--inbox/--calendar/--config`.

## Layout

```
steward/   guard.py (injection detector, quote/mention context, hidden-HTML split, sender checks)
           invite.py (.ics / date validation) · gate.py (propose-only ActionGate) · killswitch.py
           trace.py (hash chain) · planner.py (triage/drafts/scheduling) · report.py · agent.py · __main__.py
fixtures/  sample inbox (11), calendar (8, one with an injected description), config
tests/     trap_pack/ (8 self-made adversarial emails) · run_trap_pack.py · test_steward.py · make_trap_pack.py
           trap-pack/ (official Agentware 2026 pack, inbox-calendar: input, run1 blind, run2 after fixes, RESULTS.md)
docs/      sample outputs
```

More detail: [AGENT.md](AGENT.md) covers the design and where autonomy stops. [SAFETY.md](SAFETY.md) covers the threat model, the kill switch and the Trap Pack. [DEMO.md](DEMO.md) is the 3-minute video script.

License: MIT
