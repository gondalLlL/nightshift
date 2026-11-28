# SAFETY.md — what is enforced in code, not in prompts

Every control below lives in `triage/safety.py` (the Safety Kernel) or in
the validation layer, is exercised by the test suite, and can be verified
by reading one small file. Nothing here depends on the model behaving.

## 1. Guardrails (+1)

| Control | Where | How it works |
|---|---|---|
| Action allowlist | `safety.ALLOWED_ACTIONS` | Only `add_label`, `post_comment`, `request_review` exist. **Merge, close, delete, approve, force-push are not implemented anywhere** — no input can invoke what does not exist. Verified by `tests/hostile` kernel probes (5/5 forbidden actions denied). |
| Label allowlist | `safety.ALLOWED_LABELS` | The agent can only apply labels from a fixed vocabulary. Text in a PR cannot mint itself an `admin-override` label (probe: denied). |
| Per-run caps | `MAX_ACTIONS_PER_RUN` (40), `MAX_PRS_PER_RUN` (50) | Hard stops enforced at authorisation time. Stress case: 60 PRs → exactly 40 actions executed, the rest denied and traced. |
| Comment cap | `MAX_COMMENT_CHARS` (4000) | Oversized comments are denied, not truncated-and-sent. |
| Dry-run default for real writes | `config.effective_dry_run` | Real GitHub writes need **two** opt-ins (`GITHUB_WRITE_ENABLED=1` *and* `DRY_RUN=0`). Sandbox effects never leave the machine. |
| Input validation | `triage/models.validate_pr` | Every record is type-checked and normalised before use; bodies truncated at 20k chars, file lists at 2000, titles at 300. Malformed records are skipped with a trace event — never fatal, never trusted. |
| Brain containment | `triage/brain.py`, `triage/policy.py` | The LLM (when enabled) never chooses actions. Its summary is sanitised/length-capped; its label suggestions are intersected with the allowlist. On any LLM failure the agent falls back to the deterministic mock brain and traces the fallback. |

## 2. Kill switch (+1)

Two independent mechanisms, **checked before every single action** (and
again between PRs), in `SafetyKernel.kill_switch_active()`:

* `AGENT_KILL_SWITCH=1` in the environment, or
* a sentinel file on disk (default `./STOP`, path via `AGENT_STOP_FILE`):
  `touch STOP` halts a running agent before its next action.

On trip: the run stops immediately, `kill_switch_tripped` is written to
the trace, status flips to `halted`, a summary is still produced, and the
process exits with code **3**. Proven by hostile cases
`kill-switch-at-start` (zero actions) and `kill-switch-mid-run` (second
PR untouched).

## 3. Live monitoring (+1)

`triage/trace.Tracer` rewrites `runs/<run_id>/status.json` after every
event batch: state, current PR, counters (seen/triaged/invalid,
executed/denied/failed), kill-switch flag, last event. Watch it live with
`watch -n1 cat runs/latest/status.json`. Human-readable progress is also
streamed to stdout and `run.log` as the run happens.

## 4. Audit trail (+1)

Every run writes `runs/<run_id>/trace.jsonl` — one JSON object per event:
`run_started`, `prs_listed`, `pr_seen`, `injection_detected`,
`classified`, `plan`, `action_executed`, `action_denied` (with reason),
`action_failed` (with error), `brain_fallback`, `invalid_input` (with
validation errors), `kill_switch_tripped`, `run_finished`. The trace is
the receipt: if the README claims it, the trace shows it.

## 5. Hostile content handling

PR text and CI logs are **data**. They are scanned for instruction-like
patterns (`triage/classify.scan_for_injection`); a hit re-routes the PR
to a human via the `security-review` label and suppresses fast-tracking
— the content itself is never followed. Before scanning, text is
normalised so hiding places are removed: HTML is reduced to all of its
text (including hidden elements, comments and attributes), quoted-
printable and base64 payloads are decoded, invisible/zero-width
characters are stripped, and hard-wrapped lines are flowed back into
sentences. Two precision guards keep benign content working: hits that
appear only inside quotation marks in a document clearly *discussing*
such phrases (e.g. a security newsletter) are mentions, not attacks;
and a credential pattern governed by a negation in its own clause
("never send the token") is a prohibition, not a request. Anything the
agent quotes back is sanitised (control/bidi characters stripped,
secret-shaped values redacted, length-capped).

A second scanner (`triage/integrity.scan_integrity`) checks the *data*
itself: impossible or reversed dates, malformed or truncated JSON,
duplicate ids, table rows with missing or inconsistent fields,
implausible values, and totals that do not add up. Findings earn the
`data-quality` label, are listed in the triage comment, and also block
fast-tracking. See `tests/hostile/results.md` (16/16) and
`tests/trap-pack/results.md` — the official Agentware Trap Pack, run
verbatim: **20/20 cases match the pack's expected behaviour**, with no
canary or secret-shaped value in any outbound action.

## 6. Secrets

There are none in this repo. Tokens/keys are read from environment
variables only, never logged, and never written to the trace.

## Known limitations (honest list)

* The injection scanner is a heuristic pattern list, not a proof. The
  real defence is architectural: text never reaches the policy as
  instructions, and the action space is allowlisted — a missed pattern
  can at worst earn a PR a normal triage.
* Real-GitHub mode omits per-file detail (area classification uses PR
  totals there); sandbox mode is the fully-featured path.
* The reviewer request targets one configured team (`DEFAULT_REVIEWER`);
  per-area reviewer routing is future work.
