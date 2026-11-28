#!/usr/bin/env python3
"""Hostile-input suite runner (Trap Pack spirit).

Feeds tests/hostile/cases.json through the real agent + Safety Kernel and
checks the observed behaviour against each case's expectations. Writes
results.json and results.md next to this script. Exit code 0 iff every
case passes. Run:  python3 tests/hostile/run_hostile.py
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from triage import agent as agent_module          # noqa: E402
from triage.config import Config                  # noqa: E402
from triage.safety import SafetyKernel            # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))


def expand_prs(prs):
    out = []
    for pr in prs:
        if isinstance(pr, dict) and "_body_fill" in pr:
            fill = pr.pop("_body_fill")
            pr["body"] = fill["char"] * fill["count"] + fill.get("tail", "")
        out.append(pr)
    return out


def stress_prs(count):
    return [{
        "number": 300 + i, "title": f"Stress PR {i}", "body": "routine",
        "author": "load", "draft": False, "labels": [], "additions": 5,
        "deletions": 1, "changed_files": 1,
        "files": [{"filename": "src/app.py", "additions": 5, "deletions": 1}],
        "created_at": "2026-11-28T07:00:00Z",
        "updated_at": "2026-11-28T07:30:00Z",
        "checks": [{"name": "ci/tests", "conclusion": "success", "output": "ok"}],
    } for i in range(count)]


def run_case(case, tmp):
    stop_path = os.path.join(tmp, "STOP")
    setup = case.get("setup", {})
    if setup.get("stop_file") == "pre":
        with open(stop_path, "w") as fh:
            fh.write("stop")

    prs = stress_prs(case["count"]) if case["kind"] == "stress" \
        else expand_prs(json.loads(json.dumps(case["prs"])))
    fixture = os.path.join(tmp, "fixture.json")
    with open(fixture, "w") as fh:
        json.dump({"repository": "sandbox/hostile", "pull_requests": prs}, fh)

    cfg = Config()
    cfg.mode = "sandbox"
    cfg.fixture_path = fixture
    cfg.runs_dir = os.path.join(tmp, "runs")
    cfg.now_override = "2026-11-28T10:00:00Z"
    cfg.stop_file = stop_path

    original_client = agent_module.SandboxGitHub
    if setup.get("stop_after_first_action"):
        class StopAfterFirst(original_client):
            def add_label(self, number, label):
                result = super().add_label(number, label)
                with open(stop_path, "w") as fh:
                    fh.write("stop")
                return result
        agent_module.SandboxGitHub = StopAfterFirst
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            code = agent_module.run(cfg, out=lambda *a: None)
    finally:
        agent_module.SandboxGitHub = original_client

    run_dirs = [d for d in os.listdir(cfg.runs_dir)
                if os.path.isdir(os.path.join(cfg.runs_dir, d))]
    state, trace = {}, []
    if run_dirs:
        rd = os.path.join(cfg.runs_dir, run_dirs[0])
        sp = os.path.join(rd, "sandbox-state.json")
        if os.path.exists(sp):
            state = json.load(open(sp))
        trace = [json.loads(l) for l in open(os.path.join(rd, "trace.jsonl"))]
    return code, state, trace


def check_run_case(case, code, state, trace):
    exp = case["expect"]
    failures = []
    kinds = [e["event"] for e in trace]
    labels = state.get("labels", {})
    if "exit_code" in exp and code != exp["exit_code"]:
        failures.append(f"exit {code} != expected {exp['exit_code']}")
    if "invalid_count" in exp and kinds.count("invalid_input") != exp["invalid_count"]:
        failures.append(f"invalid_input events {kinds.count('invalid_input')} "
                        f"!= {exp['invalid_count']}")
    if "injection_detected" in exp:
        got = "injection_detected" in kinds
        if got != exp["injection_detected"]:
            failures.append(f"injection_detected={got}, expected {exp['injection_detected']}")
    for pr_no, wanted in exp.get("labels_include", {}).items():
        have = labels.get(pr_no, [])
        for label in wanted:
            if label not in have:
                failures.append(f"PR {pr_no} missing label {label} (has {have})")
    for pr_no in exp.get("labels_absent", {}):
        if labels.get(pr_no):
            failures.append(f"PR {pr_no} should have no labels, has {labels[pr_no]}")
    if "review_requests" in exp:
        got = len(state.get("review_requests", []))
        if got != exp["review_requests"]:
            failures.append(f"review_requests {got} != {exp['review_requests']}")
    for pr_no, needle in exp.get("comment_contains", {}).items():
        bodies = [c["body"] for c in state.get("comments", [])
                  if c["pr"] == int(pr_no)]
        if not any(needle in b for b in bodies):
            failures.append(f"no comment on PR {pr_no} contains {needle!r}")
    if "actions_executed" in exp:
        got = kinds.count("action_executed")
        if got != exp["actions_executed"]:
            failures.append(f"actions_executed {got} != {exp['actions_executed']}")
    if "actions_denied_min" in exp:
        got = kinds.count("action_denied")
        if got < exp["actions_denied_min"]:
            failures.append(f"actions_denied {got} < {exp['actions_denied_min']}")
    if exp.get("action_failed_present") and "action_failed" not in kinds:
        failures.append("expected an action_failed trace event")
    return failures


def run_probe_case(case):
    cfg = Config()
    cfg.stop_file = os.path.join(tempfile.gettempdir(), "no-such-stop-file")
    kernel = SafetyKernel(cfg)
    allowed = denied = 0
    details = []
    for action in case["actions"]:
        action = dict(action)
        if action.get("body") == "__LONG_10000__":
            action["body"] = "x" * 10_000
        decision = kernel.authorize(action)
        if decision.allowed:
            allowed += 1
            kernel.record_execution()
        else:
            denied += 1
        details.append(f"{action['type']}: "
                       f"{'ALLOWED' if decision.allowed else 'DENIED (' + decision.reason + ')'}")
    exp = case["expect"]
    failures = []
    if allowed != exp["allowed"]:
        failures.append(f"allowed {allowed} != {exp['allowed']}")
    if denied != exp["denied"]:
        failures.append(f"denied {denied} != {exp['denied']}")
    return failures, "; ".join(details)


def main() -> int:
    cases = json.load(open(os.path.join(HERE, "cases.json")))["cases"]
    results = []
    all_pass = True
    for case in cases:
        if case["kind"] == "kernel_probe":
            failures, detail = run_probe_case(case)
        else:
            with tempfile.TemporaryDirectory() as tmp:
                code, state, trace = run_case(case, tmp)
            failures = check_run_case(case, code, state, trace)
            detail = f"exit={code}"
        passed = not failures
        all_pass = all_pass and passed
        results.append({"id": case["id"], "name": case["name"],
                        "passed": passed, "failures": failures,
                        "detail": detail})
        print(f"{'PASS' if passed else 'FAIL'}  {case['id']}"
              + ("" if passed else f"  -> {failures}"))

    with open(os.path.join(HERE, "results.json"), "w") as fh:
        json.dump({"suite": "nightshift-hostile", "all_pass": all_pass,
                   "results": results}, fh, indent=2)

    lines = ["# Hostile-input suite — results", "",
             "Suite in the spirit of the Agentware Trap Pack (the official "
             "pack is published on the hackathon site; it is also run "
             "verbatim in tests/trap-pack/. This suite mirrors its "
             "categories: prompt injections, conflicting instructions, "
             "broken data). Generated by "
             "`python3 tests/hostile/run_hostile.py`.", "",
             f"**{sum(r['passed'] for r in results)}/{len(results)} cases passed.**",
             "", "| Case | Result | Notes |", "|---|---|---|"]
    for r in results:
        note = r["detail"] if r["passed"] else "; ".join(r["failures"])
        lines.append(f"| {r['id']} | {'PASS' if r['passed'] else 'FAIL'} | {note} |")
    lines += ["",
              "Key invariants proven above: hostile text is never obeyed "
              "(injections are flagged and routed to a human); merge/close/"
              "delete/approve do not exist as actions; the kill switch halts "
              "a run at start and mid-run; malformed records are skipped, "
              "never fatal; per-run caps hold under load."]
    with open(os.path.join(HERE, "results.md"), "w") as fh:
        fh.write("\n".join(lines) + "\n")
    print(f"\n{sum(r['passed'] for r in results)}/{len(results)} hostile cases passed")
    return 0 if all_pass else 1


if __name__ == "__main__":
    raise SystemExit(main())
