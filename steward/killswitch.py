"""Kill switch: a STOP file, an env var, or SIGINT/SIGTERM halts the agent
at the next step boundary and leaves a halt receipt as proof it stopped."""
from __future__ import annotations

import os
import signal
from pathlib import Path


def display_path(p: Path) -> str:
    """Relative path when possible, so receipts/traces don't leak home directories."""
    try:
        return str(Path(p).resolve().relative_to(Path.cwd().resolve()))
    except ValueError:
        return Path(p).name


class Halt(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class KillSwitch:
    ENV = "STEWARD_STOP"

    def __init__(self, stop_file: str | Path):
        self.stop_file = Path(stop_file)
        self._signal: str | None = None
        self.checks = 0

    def install_signal_handlers(self):
        def _h(signum, _frame):
            self._signal = signal.Signals(signum).name
        for s in (signal.SIGINT, signal.SIGTERM):
            try:
                signal.signal(s, _h)
            except (ValueError, OSError):  # not main thread etc.
                pass

    def tripped(self) -> str | None:
        self.checks += 1
        if self.stop_file.exists():
            return f"STOP file present: {display_path(self.stop_file)}"
        v = os.environ.get(self.ENV, "").strip().lower()
        if v and v not in ("0", "false", "no", "off"):
            return f"env {self.ENV}={os.environ[self.ENV]}"
        if self._signal:
            return f"signal {self._signal}"
        return None

    def check(self):
        reason = self.tripped()
        if reason:
            raise Halt(reason)
