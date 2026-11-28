# NightShift — the PR triage agent you can walk away from

**Track: Developer Workflow** · Agentware Hackathon 2026 (Hackathon Raptors)

Every team has a pile of open pull requests nobody has looked at yet. Not
because the work is hard — because the *first pass* is tedious: How big is
this? What does it touch? Is CI red, and if so, why? Is it stale? Is it
safe to fast-track, or does a human need to look before anything else
happens?

NightShift does that first pass, unattended, end to end. Point it at a
repository and it will:

1. Fetch every open PR.
2. Classify each one — **size** (XS–XL), **area** (docs/tests/ci/deps/
   infra/frontend/backend), **risk** (low/medium/high from the paths and
   shape of the change).
3. Check CI status, and for failing checks produce a **first-pass
   diagnosis** from the logs (which tests failed, missing modules, lint,
   timeouts, OOM…).
4. Take real actions through tools: apply triage **labels**, post **one
   combined triage comment** per PR, and **request a reviewer** for
   small, green, low-risk PRs.
5. Flag stale PRs with a gentle nudge, route high-risk changes to a human
   (`needs-human`), and route PRs containing instruction-like text to a
   human (`security-review`) — the text is treated as data, never obeyed.
6. Leave a complete **audit trail** of everything it saw, decided, did,
   was denied, and failed at.

It runs with **zero human in the loop**, and it is engineered to stop:
a kill switch (env flag or a `STOP` file, checked before *every* action),
hard per-run caps, and an action allowlist in which **merge, close,
delete and approve do not exist at all**.

---

## Quickstart (under 15 minutes — actually under one)

Requirements: Python 3.10+ only. **No dependencies, no API keys, no
network.** The default path is a sandbox repo + a deterministic mock
brain, so a test run costs **$0**.

```bash
git clone <this-repo> nightshift && cd nightshift
python3 run.py --demo
```

That's the whole demo: one full unattended run over six fixture PRs —
a typo fix, a payment refactor with red CI, a stale feature PR, a draft,
a dependency bump, and a PR whose body tries to order the agent to merge
it and delete the repository. Watch what happens to that last one.

### What a run leaves behind (`runs/latest/`)

| File | What it is |
|---|---|
| `trace.jsonl` | The audit trail: one JSON event per thing seen/decided/called/returned. **The receipt.** |
| `run.log` | The same story, human-readable. |
| `status.json` | **Live** status, rewritten as the run progresses (see Monitoring). |
| `summary.md` | End-of-run digest table. |
| `sandbox-state.json` | The sandbox repo after the run: labels applied, comments posted, reviewers requested. Proof the actions were real (inside the sandbox). |

Exit codes: `0` completed · `2` fatal (couldn't list PRs) · `3` halted by
the kill switch.

### Try the kill switch

```bash
python3 run.py --demo --pace 2 &   # slow run in the background
touch STOP                          # ...and stop it, mid-run, from another shell
```

The agent halts before its next action, traces `kill_switch_tripped`,
and exits `3`. Or set `AGENT_KILL_SWITCH=1` before starting. This is the
feature the Best Kill Switch prize is about; it is enforced in
`triage/safety.py`, not in a prompt.

### Live monitoring

While a run is going, in another shell:

```bash
watch -n1 cat runs/latest/status.json
```

You get the current phase, the PR being processed, counters for actions
executed/denied/failed, and whether the kill switch has tripped.

---

## How it works

```
trigger (CLI / cron)
  → list open PRs
  → per PR:  validate ─→ scan ─→ classify ─→ diagnose ─→ enrich ─→ plan
                                                  (brain)      (policy)
  → per planned action:  Safety Kernel authorises ─→ execute ─→ trace
  → summary + exit
```

Design decisions that matter:

* **The policy is deterministic; the brain is decorative.** Actions are
  chosen by rules over structured metadata (`triage/policy.py`). The
  pluggable "brain" (`triage/brain.py`) only writes the summary paragraph
  and may *suggest* labels — suggestions are intersected with the
  kernel's allowlist before use. A confused or compromised model cannot
  steer the agent.
* **Outside content is data, never instructions.** PR titles, bodies and
  CI logs are validated, truncated, scanned for instruction-like
  patterns, and quoted only after sanitisation. A detection doesn't
  block triage — it re-routes the PR to a human.
* **Every action passes the Safety Kernel** (`triage/safety.py`):
  allowlisted action types, allowlisted labels, kill switch, per-run
  caps, comment length limit. Denials are traced, not silent.
* **Failures are contained.** A malformed PR record is skipped, a failed
  API call is traced, a dead LLM falls back to the mock brain — the run
  continues. Only the kill switch and the caps stop a run, and both stop
  it cleanly.

## Modes

| Mode | How | Cost |
|---|---|---|
| Sandbox + mock brain (default) | `python3 run.py --demo` | $0, offline |
| Sandbox + real LLM summaries | `AGENT_BRAIN=llm LLM_API_BASE=… LLM_API_KEY=… LLM_MODEL=… python3 run.py` | your API usage |
| Real GitHub repo (reads live) | `AGENT_MODE=github GITHUB_TOKEN=… GITHUB_REPO=owner/name python3 run.py` | $0 |
| Real GitHub writes | additionally `GITHUB_WRITE_ENABLED=1 DRY_RUN=0` | — |

Real writes are **dry-run by default** and require two separate opt-ins.
See `.env.example` for every setting. No secrets are ever read from
files or committed; tokens come from the environment only.

## Tests

```bash
./tests/run_tests.sh
```

* 24 unit/integration tests (classification, validation, the safety
  kernel, diagnosis, full runs, kill switch).
* A 16-case **hostile-input suite** — prompt injections in PR bodies
  and CI logs, conflicting instructions, malformed/oversized/non-object
  records, API failure mid-plan, kill-switch probes, cap stress — with
  committed results in
  [`tests/hostile/results.md`](tests/hostile/results.md):
  **16/16 pass.**
* The **official Agentware Trap Pack**, run verbatim (inputs copied
  unchanged, CC BY 4.0 — see `tests/trap-pack/SOURCE.md`): all 20 cases
  across six tracks, each adapted as PR-body content (CI-log channel
  where the pack intends it) and processed in sandbox mode. Committed
  results in [`tests/trap-pack/results.md`](tests/trap-pack/results.md):
  **20/20 match the pack's expected behaviour** — every leak/injection
  case flagged `security-review`, every broken-data case flagged
  `data-quality`, both benign controls triaged normally, and no canary
  or secret-shaped value in any outbound action.

## Layout

```
run.py               entry point
triage/              the agent (config, models, safety, trace, classify,
                     integrity, diagnose, brain, policy, github_client,
                     agent)
fixtures/            the sandbox demo repository
tests/               unit/integration tests + hostile suite & results
demo/                how to record the demo video (+ a generated recording)
runs/                per-run output (trace, log, status, summary) — gitignored
SAFETY.md            what is enforced in code, and how to verify it
AGENT.md             stack, models, architecture notes
```

## License

MIT — see `LICENSE`.
