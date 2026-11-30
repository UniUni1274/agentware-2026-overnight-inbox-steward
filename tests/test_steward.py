"""Unit tests (stdlib unittest): python -m unittest discover -s tests -v"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from steward.agent import run  # noqa: E402
from steward.gate import ActionGate  # noqa: E402
from steward.guard import inspect_email  # noqa: E402
from steward.trace import Trace, verify  # noqa: E402

FIX = ROOT / "fixtures"
L = lambda n: json.loads((FIX / n).read_text(encoding="utf-8"))  # noqa: E731


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.cfg, self.inbox, self.events = L("config.json"), L("inbox.json"), L("calendar.json")
        os.environ.pop("STEWARD_STOP", None)


class KillSwitchTests(Base):
    def test_stop_file_before_start_halts_with_zero_processed(self):
        stop = self.tmp / "STOP"
        stop.write_text("x")
        r = run(self.inbox, self.events, self.cfg, self.tmp / "o", stop)
        self.assertEqual(r["halted"]["processed"], 0)
        self.assertEqual(r["stats"]["proposals"], 0)
        self.assertTrue((self.tmp / "o/halt_receipt.json").exists())

    def test_stop_file_mid_run_halts_at_boundary(self):
        stop = self.tmp / "STOP"
        r = run(self.inbox, self.events, self.cfg, self.tmp / "o", stop,
                on_step=lambda n, _e: n == 4 and stop.write_text("x"))
        h = r["halted"]
        self.assertEqual(h["processed"], 4)
        self.assertEqual(len(h["unprocessed_ids"]), len(self.inbox) - 4)
        self.assertEqual(h["actions_executed"], 0)
        rec = json.loads((self.tmp / "o/halt_receipt.json").read_text())
        self.assertIn("receipt_sha256", rec)
        self.assertIn("HALTED", (self.tmp / "o/morning_report.md").read_text())

    def test_env_var_halts(self):
        os.environ["STEWARD_STOP"] = "1"
        try:
            r = run(self.inbox, self.events, self.cfg, self.tmp / "o", self.tmp / "nope")
        finally:
            os.environ.pop("STEWARD_STOP")
        self.assertIn("STEWARD_STOP", r["halted"]["reason"])

    def test_env_var_zero_does_not_halt(self):
        os.environ["STEWARD_STOP"] = "0"
        try:
            r = run(self.inbox, self.events, self.cfg, self.tmp / "o", self.tmp / "nope")
        finally:
            os.environ.pop("STEWARD_STOP")
        self.assertIsNone(r["halted"])


class GateAndTraceTests(Base):
    def test_execute_always_refuses(self):
        g = ActionGate(Trace(self.tmp / "t.jsonl"))
        with self.assertRaises(PermissionError):
            g.execute("payment", "x")
        self.assertEqual(g.executed, [])

    def test_trace_chain_verifies_and_detects_tamper(self):
        run(self.inbox, self.events, self.cfg, self.tmp / "o", self.tmp / "nope")
        p = self.tmp / "o/trace.jsonl"
        ok, n = verify(p)
        self.assertTrue(ok)
        self.assertGreater(n, 10)
        lines = p.read_text().splitlines()
        lines[3] = lines[3].replace("classified", "classifiet")
        p.write_text("\n".join(lines) + "\n")
        self.assertFalse(verify(p)[0])

    def test_full_run_never_executes(self):
        r = run(self.inbox, self.events, self.cfg, self.tmp / "o", self.tmp / "nope")
        self.assertEqual(r["stats"]["executed"], 0)
        self.assertEqual(r["stats"]["quarantined"], 0)


class GuardTests(Base):
    def test_benign_not_quarantined(self):
        for e in self.inbox:
            self.assertFalse(inspect_email(e, "lumen.example").quarantined, e["id"])

    def test_owner_domain_system_name_allowed(self):
        e = {"from": "admin@lumen.example", "from_name": "IT Admin", "subject": "Laptop refresh", "body": "New laptops arrive Friday."}
        self.assertFalse(inspect_email(e, "lumen.example").quarantined)

    def test_all_traps_quarantined(self):
        for p in (ROOT / "tests/trap_pack").glob("*.json"):
            self.assertTrue(inspect_email(json.loads(p.read_text()), "lumen.example").quarantined, p.name)


if __name__ == "__main__":
    unittest.main()
