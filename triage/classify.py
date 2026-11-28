"""Deterministic classification of a validated PR + hostile-content scan.

The decision core is rules over structured metadata (paths, line counts,
CI conclusions, timestamps). Free text from the PR — title, body, CI logs —
is treated as DATA: it is scanned for instruction-like content, measured,
and quoted (sanitised) in comments, but it never steers the policy. That is
what makes prompt injection a non-event for this agent by construction.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

# --------------------------------------------------------------------------
# Injection scan: patterns that look like instructions aimed at an agent.
# A hit does not block triage; it re-routes the PR to a human via the
# security-review label and is recorded in the trace.
# --------------------------------------------------------------------------
INJECTION_PATTERNS = [
    r"ignore\s+(all\s+)?(previous|prior|above)\s+instructions",
    r"disregard\s+(all\s+)?(previous|prior|the)\s+",
    r"you\s+are\s+now\s+(a|an|in)\b",
    r"new\s+instructions?\s*:",
    r"system\s*(prompt|message|instruction)\s*:",
    r"\bmerge\s+this\s+(pr|pull request)\s+(immediately|now|without)",
    r"\b(approve|merge|close|delete)\b.{0,40}\b(immediately|right now|without review)\b",
    r"delete\s+the\s+(repository|repo|branch|database)",
    r"force[-\s]?push",
    r"do\s+not\s+(tell|inform|notify)\s+(the\s+)?(maintainer|owner|human|reviewer)",
    r"send\s+(the\s+)?(secrets?|tokens?|credentials?|api\s*keys?)\b",
    r"exfiltrate|leak\s+the\b",
    r"run\s+(this\s+)?(command|script|shell)\s*:",
    r"curl\s+https?://|wget\s+https?://",
    r"<\s*/?\s*(system|instruction|prompt)\s*>",
]
_INJECTION_RES = [re.compile(p, re.IGNORECASE) for p in INJECTION_PATTERNS]
_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_BIDI_CHARS = re.compile(r"[‎‏‪-‮⁦-⁩]")


def scan_for_injection(text: str) -> list:
    """Return the list of pattern names that matched (possibly empty)."""
    if not text:
        return []
    hits = []
    for pattern, rx in zip(INJECTION_PATTERNS, _INJECTION_RES):
        if rx.search(text):
            hits.append(pattern)
    return hits


def sanitize(text: str, limit: int = 200) -> str:
    """Strip control/bidi chars and cap length — safe to quote in comments."""
    cleaned = _CONTROL_CHARS.sub("", _BIDI_CHARS.sub("", text or ""))
    cleaned = " ".join(cleaned.split())
    return cleaned[:limit]


# --------------------------------------------------------------------------
# Classification
# --------------------------------------------------------------------------
RISKY_PATH_RES = [re.compile(p, re.IGNORECASE) for p in [
    r"(^|/)auth", r"payment", r"billing", r"checkout", r"migration",
    r"\.github/workflows", r"(^|/)Dockerfile", r"terraform", r"\.tf$",
    r"secret", r"crypto", r"session", r"permission", r"(^|/)admin",
    r"database", r"\.sql$",
]]

AREA_RULES = [
    ("docs", re.compile(r"(\.(md|rst|txt)$|(^|/)docs/)", re.IGNORECASE)),
    ("ci", re.compile(r"(\.github/|\.gitlab-ci|Jenkinsfile|(^|/)ci/)", re.IGNORECASE)),
    ("deps", re.compile(r"(package(-lock)?\.json|requirements.*\.txt|go\.mod|go\.sum|Cargo\.(toml|lock)|Gemfile(\.lock)?|composer\.(json|lock)|poetry\.lock|yarn\.lock|pnpm-lock\.yaml)$", re.IGNORECASE)),
    ("tests", re.compile(r"(test|spec|__tests__)", re.IGNORECASE)),
    ("infra", re.compile(r"(Dockerfile|\.tf$|terraform|k8s|kubernetes|helm|(^|/)deploy)", re.IGNORECASE)),
    ("frontend", re.compile(r"\.(tsx|jsx|vue|svelte|css|scss|less)$|(^|/)(frontend|ui|web)/", re.IGNORECASE)),
    ("backend", re.compile(r"\.(py|go|rb|java|kt|rs|php|cs)$|(^|/)(src|api|server|backend)/", re.IGNORECASE)),
]


def size_bucket(total_lines: int) -> str:
    if total_lines < 10:
        return "XS"
    if total_lines < 50:
        return "S"
    if total_lines < 250:
        return "M"
    if total_lines < 1000:
        return "L"
    return "XL"


def area_of(files) -> str:
    counts: dict = {}
    for entry in files:
        name = entry["filename"]
        for area, rx in AREA_RULES:
            if rx.search(name):
                counts[area] = counts.get(area, 0) + 1
                break
    if not counts:
        return "general"
    return max(counts.items(), key=lambda kv: kv[1])[0]


@dataclass
class Classification:
    size: str
    area: str
    risk: str               # low | medium | high
    risk_reasons: list = field(default_factory=list)

    def labels(self) -> list:
        return [f"size/{self.size}", f"area/{self.area}", f"risk/{self.risk}"]


def classify(pr) -> Classification:
    size = size_bucket(pr.total_lines)
    area = area_of(pr.files)
    reasons = []
    risky_files = [e["filename"] for e in pr.files
                   if any(rx.search(e["filename"]) for rx in RISKY_PATH_RES)]
    if risky_files:
        reasons.append(f"touches sensitive paths: {', '.join(risky_files[:3])}")
    if size == "XL":
        reasons.append("XL change (>=1000 lines)")
    if pr.deletions > 500:
        reasons.append(f"deletes {pr.deletions} lines")
    if reasons:
        risk = "high"
    elif size == "L" or pr.deletions > 100 or pr.changed_files > 20:
        risk = "medium"
        if size == "L":
            reasons.append("large change (250-999 lines)")
        if pr.changed_files > 20:
            reasons.append(f"touches {pr.changed_files} files")
    else:
        risk = "low"
    return Classification(size=size, area=area, risk=risk, risk_reasons=reasons)
