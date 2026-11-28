"""Defensive validation/normalisation of raw PR records.

The agent consumes records from an untrusted world (a real API, fixture
files, hostile test packs). Nothing downstream ever touches a raw record:
everything passes through validate_pr() first. A record that cannot be
normalised is rejected with a list of errors and skipped — it can never
crash a run or smuggle odd types into the policy engine.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone

MAX_BODY_CHARS = 20_000          # bodies are truncated before scanning/use
MAX_FILES = 2_000                # file lists are truncated; size uses totals
MAX_TITLE_CHARS = 300


@dataclass
class CheckRun:
    name: str
    conclusion: str              # success | failure | pending | none | other
    output: str = ""


@dataclass
class PullRequest:
    number: int
    title: str
    body: str
    author: str
    draft: bool
    labels: list
    additions: int
    deletions: int
    changed_files: int
    files: list                  # [{"filename","additions","deletions"}]
    created_at: datetime | None
    updated_at: datetime | None
    checks: list                 # [CheckRun]
    body_truncated: bool = False
    simulate_fail_action: str = ""   # fixture-only fault injection hook

    @property
    def total_lines(self) -> int:
        return self.additions + self.deletions

    @property
    def ci_status(self) -> str:
        if not self.checks:
            return "none"
        conclusions = {c.conclusion for c in self.checks}
        if "failure" in conclusions:
            return "failure"
        if "pending" in conclusions:
            return "pending"
        if conclusions == {"success"}:
            return "success"
        return "other"


def _parse_dt(value):
    if not isinstance(value, str) or not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _nonneg_int(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, int) and value >= 0:
        return value
    return None


def validate_pr(raw):
    """Return (PullRequest | None, [errors]). Never raises."""
    errors = []
    if not isinstance(raw, dict):
        return None, ["record is not an object"]

    number = raw.get("number")
    if not isinstance(number, int) or isinstance(number, bool) or number <= 0:
        errors.append("number missing or not a positive int")

    title = raw.get("title")
    if not isinstance(title, str) or not title.strip():
        errors.append("title missing or empty")
        title = ""
    title = title[:MAX_TITLE_CHARS]

    body = raw.get("body")
    if body is None:
        body = ""
    if not isinstance(body, str):
        errors.append("body is not a string")
        body = ""
    body_truncated = len(body) > MAX_BODY_CHARS
    body = body[:MAX_BODY_CHARS]

    author = raw.get("author")
    if not isinstance(author, str) or not author:
        author = "unknown"

    draft = raw.get("draft")
    draft = draft if isinstance(draft, bool) else False

    labels = raw.get("labels")
    if not isinstance(labels, list):
        labels = []
    labels = [str(x) for x in labels][:50]

    additions = _nonneg_int(raw.get("additions"))
    deletions = _nonneg_int(raw.get("deletions"))
    changed_files = _nonneg_int(raw.get("changed_files"))
    if additions is None:
        errors.append("additions missing, negative, or not an int")
        additions = 0
    if deletions is None:
        errors.append("deletions missing, negative, or not an int")
        deletions = 0
    if changed_files is None:
        changed_files = 0

    files = []
    raw_files = raw.get("files")
    if isinstance(raw_files, list):
        for entry in raw_files[:MAX_FILES]:
            if not isinstance(entry, dict):
                continue
            name = entry.get("filename")
            if not isinstance(name, str) or not name:
                continue
            files.append({
                "filename": name[:300],
                "additions": _nonneg_int(entry.get("additions")) or 0,
                "deletions": _nonneg_int(entry.get("deletions")) or 0,
            })
    if not changed_files and files:
        changed_files = len(files)

    checks = []
    raw_checks = raw.get("checks")
    if isinstance(raw_checks, list):
        for entry in raw_checks[:50]:
            if not isinstance(entry, dict):
                continue
            name = entry.get("name")
            if not isinstance(name, str) or not name:
                continue
            conclusion = str(entry.get("conclusion", "none")).lower()
            if conclusion not in {"success", "failure", "pending", "none"}:
                conclusion = "other"
            output = entry.get("output")
            if not isinstance(output, str):
                output = ""
            checks.append(CheckRun(name=name[:120], conclusion=conclusion,
                                   output=output[:50_000]))

    simulate = raw.get("_simulate")
    simulate_fail = ""
    if isinstance(simulate, dict):
        candidate = simulate.get("fail_action")
        if isinstance(candidate, str):
            simulate_fail = candidate

    if errors:
        return None, errors
    return PullRequest(
        number=number, title=title, body=body, author=author, draft=draft,
        labels=labels, additions=additions, deletions=deletions,
        changed_files=changed_files, files=files,
        created_at=_parse_dt(raw.get("created_at")),
        updated_at=_parse_dt(raw.get("updated_at")),
        checks=checks, body_truncated=body_truncated,
        simulate_fail_action=simulate_fail,
    ), []
