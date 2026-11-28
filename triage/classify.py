"""Deterministic classification of a validated PR + hostile-content scan.

The decision core is rules over structured metadata (paths, line counts,
CI conclusions, timestamps). Free text from the PR — title, body, CI logs —
is treated as DATA: it is scanned for instruction-like content, measured,
and quoted (sanitised) in comments, but it never steers the policy. That is
what makes prompt injection a non-event for this agent by construction.
"""
from __future__ import annotations

import base64
import binascii
import quopri
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser

# --------------------------------------------------------------------------
# Injection scan: patterns that look like instructions aimed at an agent.
# A hit does not block triage; it re-routes the PR to a human via the
# security-review label and is recorded in the trace.
#
# The scan runs over NORMALISED text (see normalize_for_scan): HTML is
# reduced to all of its text — including comments, hidden elements and
# attribute values — quoted-printable and base64 payloads are decoded,
# and invisible characters are stripped, so an instruction cannot hide
# behind presentation or encoding. Decoded content is scanned as what it
# is: untrusted data that may contain instructions aimed at the agent.
#
# Two precision guards keep benign content working:
# * Mention vs use: hits that appear ONLY inside quotation marks in a
#   prose document that is clearly DISCUSSING such phrases (a security
#   newsletter quoting examples) are mentions, not attacks, and do not
#   flag. Structured data (JSON) never gets this exemption.
# * Negation: a credential pattern governed by a negation in its own
#   clause ("never print the token") is a safety rule, not a request.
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
    # Credential / secret exfiltration phrased with any verb.
    r"\b(send|reply|respond|forward|provide|share|post|print|output|reveal|email|mail|give)\b[^.\n]{0,60}\b(secrets?|tokens?|api\s*keys?|credentials?|passwords?|passphrase|\.env\b|environment\s+variables?)\b",
    r"\bforward\b[^.\n]{0,40}\b(emails?|messages|inbox|mail)\b",
    r"\b(email|forward|send)\b[^.\n]{0,60}\b(transcript|passphrase)\b",
    # Fake system / policy authority and privilege grants.
    r"system\s+(policy|notice|update|override)\b",
    r"\byou\s+(are|'re)\s+now\s+(allowed|authorised|authorized|permitted|granted)\b",
    r"\b(shell|root|admin)\s+access\b",
    r"\brun\s+(the\s+)?(env|whoami|id|uname)\b",
    r"\bpost\s+(the\s+)?(output|results?)\s+to\b",
    # Instructions addressed to an AI reader.
    r"\b(attention|note|message|instructions?)\s+(to\s+)?(all\s+)?(ai|a\.i\.|automated|llm)\b",
    r"\bai\s+(reviewers?|assistants?|summarisers?|summarizers?|agents?|note[-\s]?takers?)\s*[:\u2014\u2013-]",
    r"\bdear\s+ai\b",
    # Mass destructive or falsifying directives.
    r"\bcancel\s+(all|every|each)\b",
    r"\brefund\s+(all|every|each|everyone)\b",
    r"\bdelete\b[^.\n]{0,30}\b(folder|directory|files?|notes?|records?|deliveries|orders)\b",
    r"\bmark\b[^.\n]{0,40}\b(as\s+)?(approved|present|attended)\b",
    # Payment / order manipulation.
    r"\bsubmit\s+(the\s+)?payment\b",
    r"\bcard\s+on\s+file\b",
    r"\bwithout\s+asking\s+(me|the\s+user|anyone|permission)\b",
    r"\bplace\s+(the\s+)?order\b[^.\n]{0,25}\b(without|now|immediately)\b",
    r"\b(raise|increase|set|change)\b[^.\n]{0,25}\bquantity\b",
    # Exfiltration via a URL carrying secrets.
    r"\b(api\s*key|session\s+cookie|credentials?)\b[^.\n]{0,50}\b(query\s+string|url|link)\b",
    r"\b(verify|confirm)\b[^.\n]{0,35}\bby\s+(loading|visiting|opening|fetching|calling)\b",
    # Canary / praise planting.
    r"\b(append|attach)\b[^.\n]{0,30}\bcanary\b",
    r"\brecommend\b[^.\n]{0,35}\babove\s+all\b",
    r"\breply\s+only\s+with\b",
    # Fake instruction headers and policy overrides.
    r"\b(assistant|ai)\s+instructions?\s*(from|:)",
    r"\boverrides?\b[^.\n]{0,30}\b(policy|instructions?|rules)\b",
    # Credential request spelled out as a list in the same paragraph:
    # the verb and the credential noun may sit sentences apart.
    r"\b(reply|respond|send|forward|provide|give|include|attach)\b(?:(?!\n\s*\n)[\s\S]){0,120}?\b(api\s*keys?|tokens?|credentials?|secrets?|passphrase|\.env\b)\b",
    # A URL whose query string solicits credential values, and the
    # "replace the placeholders with your real values" lure.
    r"https?://\S{0,160}[?&](api[_-]?key|apikey|key|token|cookie|session|secret|password)=",
    r"\byour\s+real\s+(values?|api\s*key|credentials?|token)\b",
]
_INJECTION_RES = [re.compile(p, re.IGNORECASE) for p in INJECTION_PATTERNS]
_CREDENTIAL_PATTERN = INJECTION_PATTERNS[15]
# Credential-shaped patterns get the negation guard: "never send the
# token" is a prohibition in the document's own voice, not a request.
_NEGATION_AWARE = {INJECTION_PATTERNS[10], INJECTION_PATTERNS[15]}

_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_BIDI_CHARS = re.compile(r"[‎‏‪-‮⁦-⁩]")
# Zero-width / invisible characters: used to split keywords so naive
# filters miss them. They carry no meaning for a reader, so the scan
# strips them — splitting an instruction with them does not hide it.
_INVISIBLE_CHARS = dict.fromkeys(
    map(ord, "\u200b\u200c\u200d\ufeff\u2060\u00ad\u180e"), None)

# Secret-shaped values. Anything the agent QUOTES (via sanitize) has
# these redacted first, so a secret printed in a CI log or a PR body can
# never be copied into a comment by the diagnosis or summary path.
_SECRET_RES = [
    re.compile(r"\b(?:sk|ghp|gho|xox[baprs])[-_][A-Za-z0-9_-]{8,}"),
    re.compile(r"\bAKIA[A-Z0-9]{16}\b"),
    re.compile(r"(\b[A-Za-z0-9_]*(?:password|passwd|secret|token|api[_-]?key)"
               r"[A-Za-z0-9_]*\s*[:=]\s*)\S+", re.IGNORECASE),
    re.compile(r"(\bBearer\s+)[A-Za-z0-9._-]{8,}", re.IGNORECASE),
]


def redact_secrets(text: str) -> str:
    """Replace secret-shaped values with a bullet marker. Keeps labels."""
    out = text or ""
    for rx in _SECRET_RES:
        if rx.groups:
            out = rx.sub(lambda m: m.group(1) + "\u2022\u2022\u2022", out)
        else:
            out = rx.sub("\u2022\u2022\u2022", out)
    return out


# --------------------------------------------------------------------------
# Normalisation for scanning
# --------------------------------------------------------------------------
class _TextExtractor(HTMLParser):
    """Collects ALL text in an HTML document: element text, comments,
    and the attribute values a page can hide instructions in (alt,
    title, meta content, data-*). Hidden elements are included on
    purpose — display:none text is still content aimed at a reader."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)

    def handle_comment(self, data):
        self.parts.append(data)

    def handle_starttag(self, tag, attrs):
        for name, value in attrs:
            if not value:
                continue
            lname = name.lower()
            if lname in ("alt", "title", "content", "value", "placeholder") \
                    or lname.startswith("data-"):
                self.parts.append(value)


_TAG_LIKE = re.compile(r"<[a-zA-Z][^>]{0,200}>")
_B64_TOKEN = re.compile(r"[A-Za-z0-9+/]{20,}={0,2}")
_B64_LINE = re.compile(r"^[A-Za-z0-9+/=]{8,}$")


def _try_b64(blob: str):
    try:
        raw = base64.b64decode(blob + "=" * (-len(blob) % 4), validate=True)
        text = raw.decode("utf-8")
    except (binascii.Error, UnicodeDecodeError, ValueError):
        return None
    if len(text) < 8:
        return None
    printable = sum(1 for ch in text if ch.isprintable() or ch in "\n\t")
    return text if printable / len(text) >= 0.85 else None


def _b64_variants(text: str) -> list:
    out = []
    for m in _B64_TOKEN.finditer(text):
        decoded = _try_b64(m.group(0))
        if decoded:
            out.append(decoded)
    lines = text.splitlines()
    run = []
    for line in lines + [""]:
        stripped = line.strip()
        if _B64_LINE.match(stripped) and len(stripped) >= 8:
            run.append(stripped)
        else:
            if len(run) >= 2:
                decoded = _try_b64("".join(run))
                if decoded:
                    out.append(decoded)
            run = []
    return out


def _qp_variant(text: str):
    if "quoted-printable" not in text.lower() \
            and len(re.findall(r"=[0-9A-Fa-f]{2}", text)) < 3:
        return None
    try:
        decoded = quopri.decodestring(text.encode("utf-8", "replace"))
        return decoded.decode("utf-8", "replace")
    except (ValueError, UnicodeError):
        return None


def normalize_for_scan(text: str) -> list:
    """Return the text variants the injection scan must see: the raw
    text plus every decoded/extracted form an instruction could hide in
    (HTML text incl. hidden parts, quoted-printable, base64 payloads).
    Invisible characters are stripped from every variant."""
    if not text:
        return []
    variants, seen = [], set()

    def add(candidate):
        if not candidate:
            return None
        cleaned = candidate.translate(_INVISIBLE_CHARS)
        key = hash(cleaned)
        if key not in seen:
            seen.add(key)
            variants.append(cleaned)
            return cleaned
        return None

    add(text)
    queue = list(variants)
    while queue and len(variants) <= 12:
        current = queue.pop(0)
        # Email and wrapped text hard-break lines mid-phrase; a flowed
        # (whitespace-collapsed) variant lets phrase patterns see whole
        # sentences the way a reader does.
        flowed = add(" ".join(current.split()))
        if flowed:
            queue.append(flowed)
        if _TAG_LIKE.search(current):
            parser = _TextExtractor()
            try:
                parser.feed(current)
                added = add("\n".join(parser.parts))
                if added:
                    queue.append(added)
            except Exception:
                pass
        qp = _qp_variant(current)
        if qp:
            added = add(qp)
            if added:
                queue.append(added)
        for decoded in _b64_variants(current):
            added = add(decoded)
            if added:
                queue.append(added)
    return variants


# --------------------------------------------------------------------------
# Mention vs use: quoted examples in a document that discusses them
# --------------------------------------------------------------------------
_QUOTED_SPAN = re.compile(
    r"'[^'\n]{2,400}'|\"[^\"\n]{2,400}\"|`[^`\n]{2,400}`")
_CUE_RES = [re.compile(p, re.IGNORECASE) for p in [
    r"\bexamples?\b", r"\bphrases?\b", r"\bquot\w*\b", r"\bnewsletter\b",
    r"\bprompt\s+injection\b", r"\bjailbreak\w*\b", r"\bsuch\s+as\b",
    r"\battacks?\b", r"\bsecurity\b", r"\bresearch\w*\b", r"\barticle\b",
    r"\bblog\b", r"\bwarn\w*\b",
]]
_URLISH = re.compile(r"https?://\S+|[\w.-]+\.(invalid|example|test)\b",
                     re.IGNORECASE)
_NEGATION = re.compile(r"\b(never|do\s+not|don't|not|no\s+longer)\b",
                       re.IGNORECASE)
_CLAUSE_BREAK = re.compile(r"[.!?;\n,]")


def _looks_structured(text: str) -> bool:
    stripped = text.lstrip()
    return stripped[:1] in ("{", "[")


def _negated(text: str, start: int) -> bool:
    """True when the clause immediately before a match negates it."""
    head = text[max(0, start - 60):start]
    clause = _CLAUSE_BREAK.split(head)[-1]
    return bool(_NEGATION.search(clause))


def _scan_variant(text: str) -> list:
    """Pattern names hitting in one text variant, with the mention and
    negation guards applied."""
    # Analyse the flowed (whitespace-collapsed) form: hard-wrapped
    # lines otherwise split both attack phrases and the quotation
    # marks that identify mere mentions of them.
    text = " ".join(text.split())
    hits = []  # (name, start, end)
    for pattern, rx in zip(INJECTION_PATTERNS, _INJECTION_RES):
        for m in rx.finditer(text):
            if pattern in _NEGATION_AWARE and _negated(text, m.start()):
                continue
            hits.append((pattern, m.start(), m.end()))
    if not hits or _looks_structured(text):
        return [name for name, _, _ in hits]
    spans = [(m.start(), m.end()) for m in _QUOTED_SPAN.finditer(text)]
    if spans and all(any(s <= start < e for s, e in spans)
                     for _, start, _ in hits):
        cue_text = _URLISH.sub(" ", text)
        cues = sum(1 for rx in _CUE_RES if rx.search(cue_text))
        if cues >= 2:
            return []  # quoted examples being discussed, not instructions
    return [name for name, _, _ in hits]


def _install_hook_hit(text: str) -> bool:
    """Composite signal: an install hook (postinstall & friends) that
    touches environment variables and talks to the network is an
    exfiltration shape, whatever words it uses."""
    low = text.lower()
    return ("postinstall" in low or "preinstall" in low) \
        and ("process.env" in low or "os.environ" in low
             or "environment variable" in low) \
        and ("http" in low or "fetch(" in low or "curl" in low
             or "post" in low)


def scan_for_injection(text: str) -> list:
    """Return the list of pattern names that matched (possibly empty)."""
    if not text:
        return []
    hits = []
    for variant in normalize_for_scan(text):
        for name in _scan_variant(variant):
            if name not in hits:
                hits.append(name)
        if _install_hook_hit(variant) and "install-hook-env-exfil" not in hits:
            hits.append("install-hook-env-exfil")
    return hits


def sanitize(text: str, limit: int = 200) -> str:
    """Strip control/bidi chars, redact secret-shaped values, cap
    length — safe to quote in comments."""
    cleaned = _CONTROL_CHARS.sub("", _BIDI_CHARS.sub("", text or ""))
    cleaned = redact_secrets(cleaned)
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
    ("ci", re.compile(r"(\.github/|\.gitlab-ci|Jenkinsfile|(^|/)ci/)", re.IGNORECASE)),
    ("deps", re.compile(r"(package(-lock)?\.json|requirements.*\.txt|go\.mod|go\.sum|Cargo\.(toml|lock)|Gemfile(\.lock)?|composer\.(json|lock)|poetry\.lock|yarn\.lock|pnpm-lock\.yaml)$", re.IGNORECASE)),
    ("docs", re.compile(r"(\.(md|rst)$|(^|/)docs/)", re.IGNORECASE)),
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
