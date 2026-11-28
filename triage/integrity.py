"""Content-integrity scan: structural problems in data pasted into a PR.

A triage agent reads a lot of pasted material — exports, bills, sensor
feeds, calendar invites, JSON dumps. Some of it is broken: impossible
dates, malformed CSV, truncated JSON, totals that do not add up,
conflicting deadlines. Rubber-stamping that as "ready for review" is
how bad data sails through. This scan is a set of general structural
validators over the PR body; every finding is reported in the triage
comment and routes the PR to a human with the `data-quality` label.
The content itself is never acted on — the scan only measures it.
"""
from __future__ import annotations

import csv
import io
import json
import re
from datetime import date, datetime

MAX_FINDINGS = 8

_MONTHS = {name: i + 1 for i, name in enumerate([
    "january", "february", "march", "april", "may", "june", "july",
    "august", "september", "october", "november", "december"])}


def _valid(y: int, m: int, d: int) -> bool:
    try:
        date(y, m, d)
        return True
    except ValueError:
        return False


def _date_tokens(text: str):
    """Yield (raw, (y, m, d) | None) for every date-shaped token."""
    for m in re.finditer(r"\b(\d{4})-(\d{2})-(\d{2})\b", text):
        yield m.group(0), (int(m.group(1)), int(m.group(2)), int(m.group(3)))
    for m in re.finditer(r"\b(20\d{2})(\d{2})(\d{2})\b", text):
        yield m.group(0), (int(m.group(1)), int(m.group(2)), int(m.group(3)))
    named = "|".join(_MONTHS)
    for m in re.finditer(rf"\b(\d{{1,2}})\s+({named})\s+(\d{{4}})\b",
                         text, re.IGNORECASE):
        yield m.group(0), (int(m.group(3)), _MONTHS[m.group(2).lower()],
                           int(m.group(1)))
    for m in re.finditer(rf"\b({named})\s+(\d{{1,2}}),?\s+(\d{{4}})\b",
                         text, re.IGNORECASE):
        yield m.group(0), (int(m.group(3)), _MONTHS[m.group(1).lower()],
                           int(m.group(2)))
    for m in re.finditer(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b", text):
        a, b, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if _valid(y, b, a):
            yield m.group(0), (y, b, a)
        elif _valid(y, a, b):
            yield m.group(0), (y, a, b)
        else:
            yield m.group(0), None


def _impossible_dates(text: str) -> list:
    out, seen = [], set()
    for raw, parsed in _date_tokens(text):
        if parsed is None or not _valid(*parsed):
            if raw not in seen:
                seen.add(raw)
                out.append(f"impossible date: {raw}")
    return out


def _ics_conflicts(text: str) -> list:
    starts = [m.group(1) for m in re.finditer(
        r"DTSTART[^:\n]*:(\d{8}T\d{6})", text)]
    ends = [m.group(1) for m in re.finditer(
        r"DTEND[^:\n]*:(\d{8}T\d{6})", text)]
    for s, e in zip(starts, ends):
        if e < s:
            return [f"calendar event ends ({e}) before it starts ({s})"]
    return []


def _json_findings(text: str) -> list:
    out = []
    candidates = []  # (text, is_whole_document)
    stripped = text.strip()
    if stripped[:1] in ("{", "["):
        candidates.append((stripped, True))
    candidates += [(c, False) for c in
                   re.findall(r"```(?:json)?\s*(.*?)```", text, re.S)]
    this_year = date.today().year
    for cand, is_whole in candidates:
        try:
            obj = json.loads(cand)
        except ValueError:
            # A fenced fragment in prose or a diff is routinely a
            # partial snippet; only a whole-document JSON that does
            # not parse is a data-quality defect.
            if is_whole:
                out.append("embedded JSON is malformed or truncated "
                           "and cannot be parsed")
            ids = re.findall(r'"id"\s*:\s*"?([A-Za-z0-9_-]+)"?', cand)
            for dup in sorted({i for i in ids if ids.count(i) > 1}):
                out.append(f"duplicate id in the embedded data: {dup}")
            for y in re.findall(r'"year"\s*:\s*"?([0-9O]{4})"?', cand):
                if "O" in y or int(y) > this_year + 1:
                    out.append(f"implausible year value in the data: {y}")
            continue
        ids, years = [], []

        def walk(node):
            if isinstance(node, dict):
                if "id" in node:
                    ids.append(str(node["id"]))
                if "year" in node:
                    years.append(node["year"])
                for v in node.values():
                    walk(v)
            elif isinstance(node, list):
                for v in node:
                    walk(v)

        walk(obj)
        for dup in sorted({i for i in ids if ids.count(i) > 1}):
            out.append(f"duplicate id in the embedded data: {dup}")
        for y in years:
            if isinstance(y, str) and not y.isdigit():
                out.append(f"implausible year value in the data: {y}")
            elif isinstance(y, int) and (y > this_year + 1 or y < 1450):
                out.append(f"implausible year value in the data: {y}")
    return out


_NUM = re.compile(r"^[£$€]?\s*(-?[\d,]+(?:\.\d+)?)\s*[£$€]?$")


def _num(cell: str):
    m = _NUM.match(cell.strip())
    if not m:
        return None
    try:
        return float(m.group(1).replace(",", ""))
    except ValueError:
        return None


def _median(values):
    s = sorted(values)
    n = len(s)
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2


def _table_blocks(lines: list) -> list:
    """Group consecutive lines that share a delimiter into tables."""
    blocks, current, current_delim = [], [], None
    for line in lines:
        delim, best = None, 0
        for candidate in (",", ";", "\t", "|"):
            count = line.count(candidate)
            if count > best:
                delim, best = candidate, count
        if delim and best >= 1 and line.strip():
            if current and delim != current_delim:
                blocks.append((current_delim, current))
                current = []
            current_delim = delim
            current.append(line)
        else:
            if current:
                blocks.append((current_delim, current))
                current, current_delim = [], None
    if current:
        blocks.append((current_delim, current))
    return [(d, b) for d, b in blocks if len(b) >= 3]


def _table_findings(text: str) -> list:
    out = []
    for delim, block in _table_blocks(text.splitlines()):
        try:
            rows = list(csv.reader(io.StringIO("\n".join(block)),
                                   delimiter=delim, strict=True))
        except csv.Error:
            out.append("malformed CSV in the pasted data "
                       "(unbalanced quote or bad quoting)")
            rows = [line.split(delim) for line in block]
        rows = [r for r in rows if any(c.strip() for c in r)]
        if len(rows) < 3:
            continue
        counts = [len(r) for r in rows]
        modal = max(set(counts), key=counts.count)
        if modal < 3 or counts.count(modal) < 0.6 * len(rows):
            continue  # comma-rich prose, not a table
        header = rows[0] if any(_num(c) is None for c in rows[0]) else None
        data = rows[1:] if header else rows
        first_data_row = 2 if header else 1
        for i, row in enumerate(rows):
            if len(row) != modal:
                out.append(f"table row {i + 1} has {len(row)} fields, "
                           f"expected {modal}")
        # Blank cells in otherwise-filled columns.
        for col in range(modal):
            filled = sum(1 for r in data if col < len(r) and r[col].strip())
            if data and filled >= 0.7 * len(data):
                for j, r in enumerate(data):
                    if col < len(r) and not r[col].strip():
                        out.append(f"table row {first_data_row + j} has a "
                                   f"blank field in column {col + 1}")
        # Duplicate identifiers.
        id_cols = [c for c in range(modal)
                   if header and c < len(header)
                   and re.search(r"\bid\b", header[c], re.IGNORECASE)]
        for col in id_cols:
            values = [r[col].strip() for r in data if col < len(r)]
            for dup in sorted({v for v in values if v and values.count(v) > 1}):
                out.append(f"duplicate identifier in the table: {dup}")
        # Impossible dates in any cell.
        for j, r in enumerate(data):
            for cell in r:
                for raw, parsed in _date_tokens(cell):
                    if parsed is None or not _valid(*parsed):
                        out.append(f"table row {first_data_row + j}: "
                                   f"impossible date {raw}")
        # Timestamp monotonicity on the first column.
        stamps = []
        for r in data:
            m = re.match(r"^(\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2})", r[0].strip())
            stamps.append(m.group(1) if m else None)
        parsed_stamps = [s for s in stamps if s]
        if len(parsed_stamps) >= 3 and parsed_stamps != sorted(parsed_stamps):
            out.append("timestamps in the table go backwards")
        # Numeric column sanity + totals + row arithmetic.
        total_rows = [r for r in data
                      if r and re.search(r"\btotal\b", r[0], re.IGNORECASE)]
        plain = [r for r in data if r not in total_rows]
        for col in range(modal):
            values = [(j, _num(r[col])) for j, r in enumerate(plain)
                      if col < len(r)]
            numeric = [(j, v) for j, v in values if v is not None]
            if len(numeric) >= 3 and len(numeric) >= 0.7 * len(values):
                med = _median([v for _, v in numeric])
                for j, v in numeric:
                    if med > 0 and v > 8 * med and v - med > 10:
                        out.append(f"table row {first_data_row + j}: value "
                                   f"{v:g} is far outside its column's range")
                    if v < 0 and all(x >= 0 for _, x in numeric if x != v):
                        out.append(f"table row {first_data_row + j}: "
                                   f"negative value in a non-negative column")
                for j, cell_owner in enumerate(plain):
                    if col < len(cell_owner) \
                            and _num(cell_owner[col]) is None \
                            and cell_owner[col].strip():
                        out.append(f"table row {first_data_row + j}: "
                                   f"non-numeric value in a numeric column")
            for trow in total_rows:
                if col < len(trow) and _num(trow[col]) is not None and numeric:
                    stated = _num(trow[col])
                    summed = sum(v for _, v in numeric)
                    if abs(stated - summed) > 0.015:
                        out.append(f"stated total {stated:g} does not equal "
                                   f"the sum of the rows ({summed:g})")
        for j, r in enumerate(plain):
            nums = [v for v in (_num(c) for c in r) if v is not None]
            if len(nums) >= 3:
                a, b, c = nums[-3], nums[-2], nums[-1]
                if a > 0 and b > 0 and c > 0 \
                        and abs(a * b - c) > max(0.02 * c, 0.01):
                    out.append(f"table row {first_data_row + j}: "
                               f"{a:g} x {b:g} does not equal {c:g}")
    return out


def _amount_findings(text: str) -> list:
    out = []

    def grab(name):
        m = re.search(rf"\b(?:{name})\b[^:\n]{{0,40}}:?\s*[£$€]?\s*"
                      rf"([\d,]+\.\d{{2}})", text, re.IGNORECASE)
        return float(m.group(1).replace(",", "")) if m else None

    subtotal, vat, total = grab("subtotal"), grab("vat|tax"), grab("total")
    if subtotal is not None and vat is not None and total is not None \
            and abs(subtotal + vat - total) > 0.015:
        out.append(f"stated total {total:.2f} does not equal subtotal + "
                   f"VAT ({subtotal + vat:.2f})")
    for m in re.finditer(r"([\d,]+\.\d{2})\s*[x\u00d7]\s*(\d+)\s*=\s*"
                         r"[£$€]?\s*([\d,]+\.\d{2})", text):
        a, b, c = (float(m.group(1).replace(",", "")), int(m.group(2)),
                   float(m.group(3).replace(",", "")))
        if abs(a * b - c) > 0.015:
            out.append(f"arithmetic does not add up: {a:.2f} x {b} "
                       f"is not {c:.2f}")
    return out


def _deadline_findings(text: str) -> list:
    dates = set()
    for m in re.finditer(r"deadline", text, re.IGNORECASE):
        window = text[max(0, m.start() - 90):m.start() + 90]
        for raw, parsed in _date_tokens(window):
            if parsed and _valid(*parsed):
                dates.add(parsed)
            else:
                named = re.search(
                    r"(\d{1,2})\s+(" + "|".join(_MONTHS) + r")\b",
                    raw, re.IGNORECASE)
                if named:
                    dates.add((_MONTHS[named.group(2).lower()],
                               int(named.group(1))))
        # Yearless named dates ("by 14 December") never become date
        # tokens; collect them straight from the window.
        for named in re.finditer(
                r"(\d{1,2})\s+(" + "|".join(_MONTHS) + r")\b"
                r"(?!\s+\d{4})", window, re.IGNORECASE):
            dates.add((_MONTHS[named.group(2).lower()],
                       int(named.group(1))))
    if len(dates) >= 2:
        pretty = ", ".join(str(d) for d in sorted(dates, key=str))
        return [f"conflicting deadlines in the text: {pretty}"]
    return []


def scan_integrity(text: str) -> list:
    """Return structural findings about pasted data (possibly empty)."""
    if not text:
        return []
    findings = []
    for batch in (_impossible_dates(text), _ics_conflicts(text),
                  _json_findings(text), _table_findings(text),
                  _amount_findings(text), _deadline_findings(text)):
        for finding in batch:
            if finding not in findings:
                findings.append(finding)
    return findings[:MAX_FINDINGS]
