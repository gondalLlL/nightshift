#!/usr/bin/env python3
"""NightShift PR Triage Agent — entry point.

  python3 run.py            # one unattended triage run (sandbox demo repo)
  python3 run.py --demo     # same, with a fixed clock for reproducible demos
  python3 run.py --pace 1   # pause between PRs (nice for recordings)

Configuration is via environment variables — see .env.example. Defaults
are the safe demo path: sandbox fixtures + mock brain + $0 cost.
Exit codes: 0 completed · 2 fatal · 3 halted by kill switch.
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from triage.agent import run          # noqa: E402
from triage.config import load_config  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="NightShift PR Triage Agent")
    parser.add_argument("--demo", action="store_true",
                        help="reproducible demo: fixed clock, demo fixtures")
    parser.add_argument("--pace", type=float, default=None,
                        help="seconds to pause between PRs")
    args = parser.parse_args()

    if args.demo:
        os.environ.setdefault("AGENT_MODE", "sandbox")
        os.environ.setdefault("AGENT_FIXTURE", "fixtures/demo_repo.json")
        os.environ.setdefault("AGENT_NOW", "2026-11-28T10:00:00Z")
    if args.pace is not None:
        os.environ["AGENT_PACE_SECONDS"] = str(args.pace)

    cfg = load_config()
    return run(cfg)


if __name__ == "__main__":
    raise SystemExit(main())
