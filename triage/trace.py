"""Audit trail + live monitoring.

Every run creates runs/<run_id>/ containing:
  trace.jsonl  — one JSON object per event: what the agent saw, decided,
                 called and got back. This is the receipt judges read.
  run.log      — the same story in human-readable lines.
  status.json  — LIVE status, rewritten after every event batch: current
                 phase, PR being processed, counters, last action, and
                 whether the kill switch has tripped. Watch it with:
                   watch -n1 cat runs/latest/status.json
  summary.md   — end-of-run digest (also printed to stdout).

runs/latest is a symlink to the newest run directory.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone


def _ts() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Tracer:
    def __init__(self, runs_dir: str, run_id: str):
        self.run_dir = os.path.join(runs_dir, run_id)
        os.makedirs(self.run_dir, exist_ok=True)
        self._trace_path = os.path.join(self.run_dir, "trace.jsonl")
        self._log_path = os.path.join(self.run_dir, "run.log")
        self._status_path = os.path.join(self.run_dir, "status.json")
        self.status = {
            "run_id": run_id,
            "state": "starting",
            "started_at": _ts(),
            "updated_at": _ts(),
            "current_pr": None,
            "prs_seen": 0,
            "prs_triaged": 0,
            "prs_invalid": 0,
            "actions_executed": 0,
            "actions_denied": 0,
            "actions_failed": 0,
            "kill_switch_tripped": False,
            "last_event": None,
        }
        latest = os.path.join(runs_dir, "latest")
        try:
            if os.path.islink(latest) or os.path.exists(latest):
                os.remove(latest)
            os.symlink(run_id, latest)
        except OSError:
            pass
        self._write_status()

    # -- internals ---------------------------------------------------------
    def _append(self, path: str, text: str) -> None:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(text)

    def _write_status(self) -> None:
        self.status["updated_at"] = _ts()
        tmp = self._status_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(self.status, fh, indent=2)
        os.replace(tmp, self._status_path)

    # -- public API --------------------------------------------------------
    def event(self, kind: str, human: str = "", **fields) -> None:
        record = {"ts": _ts(), "event": kind, **fields}
        self._append(self._trace_path, json.dumps(record, default=str) + "\n")
        if human:
            self._append(self._log_path, f"[{record['ts']}] {human}\n")
            print(human, flush=True)
        self.status["last_event"] = kind
        self._write_status()

    def set_state(self, state: str, **fields) -> None:
        self.status["state"] = state
        self.status.update(fields)
        self._write_status()

    def bump(self, counter: str, by: int = 1) -> None:
        self.status[counter] = self.status.get(counter, 0) + by
        self._write_status()

    def write_summary(self, text: str) -> None:
        with open(os.path.join(self.run_dir, "summary.md"), "w", encoding="utf-8") as fh:
            fh.write(text)
