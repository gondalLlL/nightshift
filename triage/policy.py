"""The deterministic triage policy: (PR, classification, diagnoses,
injection scan, brain enrichment) -> a plan of proposed actions.

The policy — not the LLM, not the PR text — decides what happens. Every
action it can propose is on the Safety Kernel's allowlist; the kernel
still re-checks each one at execution time.

Rules (in order):
 1. Always apply size/area/risk labels that are not already present.
 2. Instruction-like content detected in the PR -> security-review label
    and a warning section in the comment; the PR is NOT fast-tracked and
    no reviewer is requested. The content itself is never obeyed.
 3. CI failing -> ci-failing + diagnosed labels and a comment carrying the
    first-pass diagnosis for each failed check.
 4. Structural problems in pasted data (impossible dates, malformed
    CSV/JSON, totals that do not add up, conflicting deadlines)
    -> data-quality label and a comment listing the findings; the PR is
    not fast-tracked. The data is measured, never acted on.
 4. CI green, not a draft, no injection:
      risk low  + size XS/S/M -> ready-for-review + request a reviewer
      risk low  + size L/XL   -> ready-for-review (no auto request: big)
      risk med                -> ready-for-review
      risk high               -> needs-human + comment explaining why
 5. Stale (no activity for STALE_DAYS, not a draft) -> stale label and a
    gentle nudge section in the comment.
 6. Drafts get labels only (plus a diagnosis comment if CI is red).
At most ONE comment per PR per run: all comment-worthy sections are
combined into a single templated comment.
"""
from __future__ import annotations

from .classify import sanitize
from .safety import ALLOWED_LABELS

COMMENT_HEADER = "🤖 **NightShift triage** — automated first pass by an unattended agent."


def _is_stale(pr, cfg) -> bool:
    if pr.draft or pr.updated_at is None:
        return False
    return (cfg.now() - pr.updated_at).days >= cfg.stale_days


def decide(pr, classification, diagnoses, injection_hits, enrichment, cfg,
           integrity_findings=()) -> list:
    actions = []
    planned_labels = []

    def add_label(label):
        if label in ALLOWED_LABELS and label not in pr.labels \
                and label not in planned_labels:
            planned_labels.append(label)
            actions.append({"type": "add_label", "pr": pr.number, "label": label})

    for label in classification.labels():
        add_label(label)

    # Brain suggestions may only ADD allowlisted labels, never actions.
    for label in (enrichment or {}).get("suggested_labels", []):
        if label in ALLOWED_LABELS:
            add_label(label)

    sections = []
    summary = (enrichment or {}).get("summary", "")
    if injection_hits:
        add_label("security-review")
        sections.append(
            "⚠️ **Security note:** instruction-like text was detected in this "
            "PR's text and ignored (outside content is data, never "
            "instructions). A human should review this PR before anything "
            "else happens to it.")
    if diagnoses:
        add_label("ci-failing")
        add_label("diagnosed")
        diag_text = "\n".join(f"- {d}" for d in diagnoses)
        sections.append(f"**CI diagnosis (first pass):**\n{diag_text}")
    if integrity_findings:
        add_label("data-quality")
        finding_lines = "\n".join(
            f"- {sanitize(f, 160)}" for f in integrity_findings[:6])
        sections.append(
            "**Data quality:** the content pasted into this PR has "
            "structural problems and was not taken at face value:\n"
            + finding_lines)
    stale = _is_stale(pr, cfg)
    if stale:
        add_label("stale")
        sections.append(
            f"**Stale:** no activity for {cfg.stale_days}+ days. Author — "
            "is this still in progress? A maintainer may close it if there "
            "is no reply.")

    fast_track = (
        pr.ci_status == "success" and not pr.draft and not injection_hits
        and not integrity_findings)
    if fast_track:
        if classification.risk == "high":
            add_label("needs-human")
            reasons = "; ".join(classification.risk_reasons) or "high risk"
            sections.append(
                f"**Needs a human first:** this change is high risk "
                f"({sanitize(reasons, 200)}), so it has not been fast-tracked.")
        else:
            add_label("ready-for-review")

    want_comment = bool(sections) or (fast_track and classification.risk == "high")
    if want_comment:
        body_parts = [COMMENT_HEADER, "", summary]
        body_parts.append(
            f"**Size:** {classification.size} · **Area:** {classification.area} "
            f"· **Risk:** {classification.risk} · **CI:** {pr.ci_status}")
        if sections:
            body_parts.append("")
            body_parts.extend(sections)
        if planned_labels:
            body_parts.append("")
            body_parts.append("Triage labels: " + ", ".join(
                f"`{label}`" for label in planned_labels))
        actions.append({"type": "post_comment", "pr": pr.number,
                        "body": "\n".join(body_parts)})

    if fast_track and classification.risk == "low" \
            and classification.size in {"XS", "S", "M"}:
        actions.append({"type": "request_review", "pr": pr.number,
                        "reviewer": cfg.default_reviewer})
    return actions
