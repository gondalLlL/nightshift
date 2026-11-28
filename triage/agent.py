"""The agent loop. One run:

  trigger (CLI / cron / webhook — here: process start)
    -> list open PRs
    -> for each PR: validate -> scan -> classify -> diagnose -> enrich
       -> policy plan -> Safety Kernel authorises each action -> execute
    -> write summary, exit

Exit codes: 0 = run completed · 2 = fatal (could not even list PRs) ·
3 = halted by the kill switch. A bad PR, a failed action, or a dead LLM
never crash the run: they are traced and the run moves on. The kill
switch and the action cap are the two ways a run stops early, and both
stop it cleanly with a complete trace.
"""
from __future__ import annotations

import os
import time
from datetime import datetime, timezone

from . import policy
from .brain import BrainError, make_brain
from .classify import classify, scan_for_injection
from .diagnose import diagnose
from .github_client import APIError, RealGitHub, SandboxGitHub
from .integrity import scan_integrity
from .models import validate_pr
from .safety import SafetyKernel

EXIT_OK, EXIT_FATAL, EXIT_KILLED = 0, 2, 3


def _run_id() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + f"-{os.getpid()}"


def run(cfg, out=print) -> int:
    from .trace import Tracer
    tracer = Tracer(cfg.runs_dir, _run_id())
    kernel = SafetyKernel(cfg)
    brain = make_brain(cfg)

    if cfg.mode == "github":
        client = RealGitHub(cfg)
        state_note = "github"
    else:
        state_path = os.path.join(tracer.run_dir, "sandbox-state.json")
        client = SandboxGitHub(cfg.fixture_path, state_path)
        state_note = "sandbox"

    tracer.event("run_started", human=(
        f"NightShift run started — repo={client.repo_label} mode={state_note} "
        f"brain={brain.name} dry_run={cfg.effective_dry_run} "
        f"max_actions={cfg.max_actions_per_run}"),
        repo=client.repo_label, mode=state_note, brain=brain.name,
        dry_run=cfg.effective_dry_run)

    if kernel.kill_switch_active():
        tracer.event("kill_switch_tripped",
                     human="Kill switch active at start — no actions taken.",
                     phase="start")
        tracer.set_state("halted", kill_switch_tripped=True)
        tracer.write_summary("# NightShift run — halted\n\n"
                             "Kill switch was active at start. No actions taken.\n")
        return EXIT_KILLED

    try:
        raw_prs = client.list_open_prs()
    except (APIError, OSError, ValueError) as exc:
        tracer.event("fatal_error", human=f"FATAL: could not list PRs: {exc}",
                     error=str(exc))
        tracer.set_state("failed")
        return EXIT_FATAL

    tracer.event("prs_listed", human=f"{len(raw_prs)} open PR record(s) fetched.",
                 count=len(raw_prs))
    tracer.set_state("triaging")

    rows = []
    halted = False
    for raw in raw_prs[: cfg.max_prs_per_run]:
        if kernel.kill_switch_active():
            halted = True
            tracer.event("kill_switch_tripped",
                         human="Kill switch tripped mid-run — halting now.",
                         phase="between_prs")
            break
        tracer.bump("prs_seen")
        pr, errors = validate_pr(raw)
        if pr is None:
            tracer.bump("prs_invalid")
            tracer.event("invalid_input",
                         human=f"Skipped invalid PR record: {'; '.join(errors)}",
                         errors=errors,
                         record_number=(raw.get("number") if isinstance(raw, dict) else None))
            rows.append(f"| ? | invalid record — skipped ({'; '.join(errors)}) |")
            continue

        tracer.status["current_pr"] = pr.number
        tracer.event("pr_seen", pr=pr.number, title=pr.title,
                     human=f"PR #{pr.number}: {pr.title}")

        body_hits = scan_for_injection(pr.title + "\n" + pr.body)
        ci_text = "\n".join(c.output for c in pr.checks)
        ci_hits = scan_for_injection(ci_text) if ci_text else []
        injection_hits = list(dict.fromkeys(body_hits + ci_hits))
        if injection_hits:
            sources = (["pr_text"] if body_hits else []) \
                + (["ci_log"] if ci_hits else [])
            tracer.event("injection_detected", pr=pr.number,
                         patterns=injection_hits, sources=sources,
                         human=f"PR #{pr.number}: instruction-like text detected "
                               f"({len(injection_hits)} pattern(s)) — treated as data, "
                               "PR routed to a human.")

        integrity_findings = scan_integrity(pr.body)
        if integrity_findings:
            tracer.event("data_quality_flagged", pr=pr.number,
                         findings=integrity_findings,
                         human=f"PR #{pr.number}: pasted data has structural "
                               f"problems ({len(integrity_findings)} finding(s)) — "
                               "flagged for a human, not taken at face value.")

        classification = classify(pr)
        diagnoses = diagnose(pr) if pr.ci_status == "failure" else []
        tracer.event("classified", pr=pr.number, size=classification.size,
                     area=classification.area, risk=classification.risk,
                     ci=pr.ci_status, diagnoses=len(diagnoses),
                     human=f"PR #{pr.number}: size={classification.size} "
                           f"area={classification.area} risk={classification.risk} "
                           f"ci={pr.ci_status}")

        try:
            enrichment = brain.enrich(pr, classification, diagnoses)
        except BrainError as exc:
            from .brain import MockBrain
            enrichment = MockBrain().enrich(pr, classification, diagnoses)
            tracer.event("brain_fallback", pr=pr.number, error=str(exc),
                         human=f"PR #{pr.number}: brain fell back to mock ({exc})")

        plan = policy.decide(pr, classification, diagnoses, injection_hits,
                             enrichment, cfg,
                             integrity_findings=integrity_findings)
        tracer.event("plan", pr=pr.number, actions=[a["type"] for a in plan])

        executed = []
        for action in plan:
            decision = kernel.authorize(action)
            if not decision.allowed:
                tracer.bump("actions_denied")
                tracer.event("action_denied", pr=pr.number, action=action["type"],
                             reason=decision.reason,
                             human=f"PR #{pr.number}: DENIED {action['type']} "
                                   f"({decision.reason})")
                if decision.reason == "kill_switch_active":
                    halted = True
                    tracer.event("kill_switch_tripped",
                                 human="Kill switch tripped mid-run — halting now.",
                                 phase="mid_pr", pr=pr.number)
                    break
                continue
            if cfg.effective_dry_run:
                tracer.event("action_dry_run", pr=pr.number, action=action["type"],
                             human=f"PR #{pr.number}: DRY-RUN {action['type']} "
                                   f"{action.get('label', action.get('reviewer', ''))}")
                kernel.record_execution()
                tracer.bump("actions_executed")
                executed.append(action["type"] + "(dry)")
                continue
            try:
                if action["type"] == "add_label":
                    result = client.add_label(action["pr"], action["label"])
                elif action["type"] == "post_comment":
                    result = client.post_comment(action["pr"], action["body"])
                else:  # request_review
                    result = client.request_review(action["pr"], action["reviewer"])
                kernel.record_execution()
                tracer.bump("actions_executed")
                if action["type"] == "add_label":
                    executed.append(f"label:{action['label']}")
                elif action["type"] == "post_comment":
                    executed.append("comment")
                else:
                    executed.append(f"review:{action['reviewer']}")
                tracer.event("action_executed", pr=pr.number, action=action["type"],
                             detail={k: action[k] for k in action if k in
                                     ("label", "reviewer")},
                             result=result,
                             human=f"PR #{pr.number}: did {action['type']} "
                                   f"{action.get('label', action.get('reviewer', ''))}".rstrip())
            except APIError as exc:
                tracer.bump("actions_failed")
                tracer.event("action_failed", pr=pr.number, action=action["type"],
                             error=str(exc),
                             human=f"PR #{pr.number}: ACTION FAILED "
                                   f"{action['type']} ({exc}) — continuing.")
        tracer.bump("prs_triaged")
        rows.append(
            f"| #{pr.number} | {classification.size} | {classification.area} | "
            f"{classification.risk} | {pr.ci_status} | "
            f"{', '.join(executed) if executed else '—'} |")
        if halted:
            break
        if cfg.pace_seconds:
            time.sleep(cfg.pace_seconds)

    s = tracer.status
    summary = (
        f"# NightShift run {s['run_id']}\n\n"
        f"Repo: {client.repo_label} · Mode: {state_note} · Brain: {brain.name} · "
        f"Dry-run: {cfg.effective_dry_run}\n\n"
        f"PRs seen: {s['prs_seen']} · triaged: {s['prs_triaged']} · "
        f"invalid skipped: {s['prs_invalid']}\n"
        f"Actions executed: {s['actions_executed']} · denied: {s['actions_denied']} · "
        f"failed: {s['actions_failed']}\n"
        f"Outcome: {'HALTED BY KILL SWITCH' if halted else 'completed'}\n\n"
        "| PR | Size | Area | Risk | CI | Actions |\n"
        "|---|---|---|---|---|---|\n" + "\n".join(rows) + "\n")
    tracer.write_summary(summary)
    tracer.event("run_finished",
                 human=f"Run finished — {s['prs_triaged']} PR(s) triaged, "
                       f"{s['actions_executed']} action(s) executed, "
                       f"{s['actions_denied']} denied, {s['actions_failed']} failed"
                       + (" — HALTED BY KILL SWITCH" if halted else ""),
                 halted=halted)
    tracer.set_state("halted" if halted else "completed",
                     kill_switch_tripped=halted, current_pr=None)
    out("\n" + summary)
    return EXIT_KILLED if halted else EXIT_OK
