# AGENT.md — NightShift

## What it is
An autonomous pull-request triage agent for the **Developer Workflow**
track: first-pass triage of open PRs (classify, check CI, diagnose
failures, label, comment, request reviewers, flag stale/high-risk/
hostile PRs for humans), running unattended end to end.

## Stack
* **Language:** Python 3.12 (runs on 3.10+), **standard library only** —
  no pip installs, nothing to break between clone and run.
* **Runtime:** single process, CLI-triggered (`run.py`); designed to be
  fired by cron/webhook in production use.
* **State:** local JSON files per run (`runs/<run_id>/`); sandbox repo
  state persisted as JSON. No database.

## Models
* **Default brain — `mock`:** a deterministic, rule-based summariser.
  No model weights, no API, $0. This is what judges run.
* **Optional brain — `llm`:** any OpenAI-compatible chat endpoint
  (`LLM_API_BASE`, `LLM_API_KEY`, `LLM_MODEL`; e.g. gpt-4o-mini, a local
  Ollama/vLLM server). Used only to phrase the summary paragraph and
  suggest labels. All decisions remain with the deterministic policy;
  all actions remain gated by the Safety Kernel; any LLM failure falls
  back to the mock brain with the fallback recorded in the trace.

## Architecture
```
triage/config.py         env-driven configuration, safe defaults
triage/models.py         defensive validation/normalisation of PR records
triage/classify.py       size/area/risk classification + injection scan
triage/diagnose.py       failed-CI diagnosis from check output
triage/brain.py          pluggable summariser (mock | llm), contained
triage/policy.py         deterministic action planning
triage/safety.py         THE SAFETY KERNEL: allowlists, caps, kill switch
triage/github_client.py  sandbox fixture client + real GitHub REST client
triage/trace.py          JSONL audit trail + live status.json + run log
triage/agent.py          the run loop that ties it together
run.py                   CLI entry point
```

## Inputs / outputs
* **In:** a fixture repo (`fixtures/demo_repo.json`) in sandbox mode, or
  the GitHub REST API in github mode.
* **Out:** labels, one triage comment per PR that needs one, reviewer
  requests (sandbox: recorded in `sandbox-state.json`; github mode: real
  API calls, dry-run gated), plus the per-run trace/log/status/summary.

## Safety summary
Action + label allowlists, per-run caps, dual kill switch (env flag /
STOP file) checked before every action, dry-run default for real writes,
hostile-content scanning with human routing. Full statement: `SAFETY.md`.
