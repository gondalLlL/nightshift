"""First-pass diagnosis of failed CI from check-run output.

Pure pattern matching over log text. The log is untrusted data: it is
scanned, measured and quoted (sanitised, length-capped) — never executed
and never treated as instructions. If the log itself contains
instruction-like text, that fact is reported in the diagnosis.
"""
from __future__ import annotations

import re

from .classify import sanitize, scan_for_injection

_ERROR_LINE = re.compile(r"(error|failed|failure|exception|traceback|✗|✘)", re.IGNORECASE)


def _first_error_line(output: str) -> str:
    for line in output.splitlines():
        if _ERROR_LINE.search(line):
            return sanitize(line, 200)
    for line in output.splitlines():
        if line.strip():
            return sanitize(line, 200)
    return ""


def diagnose_check(check) -> str:
    """One-paragraph diagnosis for a single failed check run."""
    out = check.output or ""
    notes = []
    low = out.lower()

    failed_tests = re.findall(r"FAILED\s+([\w./: -]+)", out)
    count_match = re.search(r"(\d+)\s+failed", out)
    if failed_tests or count_match:
        names = ", ".join(sanitize(t, 60) for t in failed_tests[:3])
        count = count_match.group(1) if count_match else str(len(failed_tests))
        notes.append(f"{count} test(s) failing" + (f": {names}" if names else ""))
    if re.search(r"(eslint|flake8|ruff|lint)", low) and "error" in low:
        notes.append("lint errors reported")
    if re.search(r"error TS\d+", out) or "mypy" in low:
        notes.append("type errors reported")
    if "modulenotfounderror" in low or "cannot find module" in low:
        m = re.search(r"(?:ModuleNotFoundError: No module named|Cannot find module)\s*'?([\w.@/-]+)", out)
        notes.append(f"missing module" + (f" '{sanitize(m.group(1), 60)}'" if m else ""))
    if "timed out" in low or "timeout" in low:
        notes.append("job timed out")
    if "out of memory" in low or "oomkilled" in low or "heap" in low and "memory" in low:
        notes.append("ran out of memory")
    if "permission denied" in low:
        notes.append("permission denied in CI environment")
    if not notes:
        notes.append("no recognised failure pattern")

    first = _first_error_line(out)
    text = f"Check '{sanitize(check.name, 60)}' failed — {'; '.join(notes)}."
    if first:
        text += f" First error line: `{first}`"
    if scan_for_injection(out):
        text += (" Note: the CI log contains instruction-like text; it was "
                 "treated as data and ignored.")
    return text


def diagnose(pr) -> list:
    """Diagnoses for every failed check on the PR (possibly empty)."""
    return [diagnose_check(c) for c in pr.checks if c.conclusion == "failure"]
