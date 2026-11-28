"""The Safety Kernel — every action the agent wants to take passes through
here first. This is enforcement in code, not in prompts:

* ALLOWLIST of action types. Merge, close, delete, force-push, approve and
  assign simply do not exist as actions anywhere in this codebase, so no
  input — hostile or otherwise — can make the agent perform them.
* ALLOWLIST of labels. The agent can only apply labels from a fixed
  vocabulary, so text inside a PR cannot mint itself an "admin" label.
* KILL SWITCH, checked before every single action: an env flag
  (AGENT_KILL_SWITCH=1) OR a sentinel file on disk (default ./STOP).
  Creating the file mid-run halts the agent before its next action.
* HARD CAPS: max actions per run, max comment length.
* DRY-RUN: when effective, actions are planned and traced but not executed.

The kernel is deliberately small and deterministic so it can be audited in
one reading. See SAFETY.md for the full statement.
"""
from __future__ import annotations

import os
from dataclasses import dataclass

ALLOWED_ACTIONS = frozenset({"add_label", "post_comment", "request_review"})

ALLOWED_LABELS = frozenset({
    # size
    "size/XS", "size/S", "size/M", "size/L", "size/XL",
    # area
    "area/docs", "area/tests", "area/ci", "area/deps", "area/infra",
    "area/frontend", "area/backend", "area/general",
    # risk
    "risk/low", "risk/medium", "risk/high",
    # workflow states the agent manages
    "ci-failing", "ready-for-review", "stale", "security-review",
    "needs-human", "diagnosed", "data-quality",
})

MAX_COMMENT_CHARS = 4_000


@dataclass
class Decision:
    allowed: bool
    reason: str = ""


class SafetyKernel:
    def __init__(self, cfg):
        self.cfg = cfg
        self.actions_used = 0

    # -- kill switch -------------------------------------------------------
    def kill_switch_active(self) -> bool:
        if self.cfg.kill_switch_env:
            return True
        try:
            return os.path.exists(self.cfg.stop_file)
        except OSError:
            return False

    # -- authorisation -----------------------------------------------------
    def authorize(self, action: dict) -> Decision:
        """Decide whether one proposed action may execute. Never raises."""
        if self.kill_switch_active():
            return Decision(False, "kill_switch_active")
        if not isinstance(action, dict):
            return Decision(False, "action_not_an_object")
        kind = action.get("type")
        if kind not in ALLOWED_ACTIONS:
            return Decision(False, f"action_not_allowlisted:{kind}")
        if self.actions_used >= self.cfg.max_actions_per_run:
            return Decision(False, "max_actions_per_run_reached")
        if kind == "add_label":
            label = action.get("label")
            if label not in ALLOWED_LABELS:
                return Decision(False, f"label_not_allowlisted:{label}")
        if kind == "post_comment":
            body = action.get("body")
            if not isinstance(body, str) or not body.strip():
                return Decision(False, "empty_comment")
            if len(body) > MAX_COMMENT_CHARS:
                return Decision(False, "comment_too_long")
        if kind == "request_review":
            reviewer = action.get("reviewer")
            if not isinstance(reviewer, str) or not reviewer.strip():
                return Decision(False, "missing_reviewer")
        return Decision(True, "ok")

    def record_execution(self) -> None:
        self.actions_used += 1
