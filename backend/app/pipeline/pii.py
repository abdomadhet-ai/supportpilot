"""Step 2: mask personal data before any text is sent to the LLM.

Detected: emails, card numbers (Luhn-checked), IBANs, Egyptian national IDs (14 digits),
phone numbers, and long digit runs that look like account numbers. Order ids such as
ORD-1001 are kept: the model needs them. Arabic-Indic digits (٠-٩, ۰-۹) are detected too.

The pipeline only stores the masked text (messages.body_redacted); the mapping back to the
real values lives in memory for this run only.
"""

import re
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.enums import MessageDirection
from app.db.models import Message
from app.pipeline.context import PipelineContext, StepResult

_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")

# Order matters: more specific patterns first. Each match is masked once.
_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("EMAIL", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")),
    ("IBAN", re.compile(r"\b[A-Z]{2}\d{2}(?:[ ]?[A-Z0-9]{4}){3,7}(?:[ ]?[A-Z0-9]{1,4})?\b")),
    ("CARD", re.compile(r"(?<![\w-])(?:\d[ -]?){12,18}\d(?![\w-])")),
    ("NATIONAL_ID", re.compile(r"(?<![\w-])[23]\d{13}(?![\w-])")),
    ("PHONE", re.compile(r"(?<![\w-])\+?\d[\d \-()]{7,16}\d(?![\w-])")),
]


def _luhn_ok(digits: str) -> bool:
    total, alt = 0, False
    for ch in reversed(digits):
        d = int(ch)
        if alt:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
        alt = not alt
    return total % 10 == 0


def _looks_like_phone(raw: str, digits: str) -> bool:
    """Phones start with + or 0 (local/international); bare digit runs need 10+ digits.
    Keeps dates (2026-12-01), amounts and short codes unmasked."""
    if not 8 <= len(digits) <= 15:
        return False
    return raw.lstrip("( ").startswith(("+", "0")) or len(digits) >= 10


@dataclass
class Redaction:
    text: str
    # placeholder -> original value, for this run only
    mapping: dict[str, str] = field(default_factory=dict)

    @property
    def counts(self) -> dict[str, int]:
        """Kinds of PII in this text (the shared mapping may hold other messages' values)."""
        out: dict[str, int] = {}
        for key in self.mapping:
            if key not in self.text:
                continue
            kind = key.strip("[]").rsplit("_", 1)[0]
            out[kind] = out.get(kind, 0) + 1
        return out


def redact(text: str, mapping: dict[str, str] | None = None) -> Redaction:
    """Mask PII in text. Pass a shared mapping to keep placeholders stable across messages."""
    mapping = {} if mapping is None else mapping
    reverse = {v: k for k, v in mapping.items()}
    # Same length, so spans found on the ASCII-digit copy apply to the original text.
    probe = text.translate(_DIGITS)
    spans: list[tuple[int, int, str]] = []

    def taken(a: int, b: int) -> bool:
        return any(a < e and s < b for s, e, _ in spans)

    for kind, pattern in _PATTERNS:
        for m in pattern.finditer(probe):
            a, b = m.span()
            if taken(a, b):
                continue
            digits = "".join(ch for ch in m.group() if ch.isdigit())
            if kind == "CARD" and not (13 <= len(digits) <= 19 and _luhn_ok(digits)):
                continue
            if kind == "PHONE" and not _looks_like_phone(m.group(), digits):
                continue
            spans.append((a, b, kind))

    out, last = [], 0
    for a, b, kind in sorted(spans):
        original = text[a:b]
        placeholder = reverse.get(original)
        if placeholder is None:
            n = sum(1 for k in mapping if k.startswith(f"[{kind}_")) + 1
            placeholder = f"[{kind}_{n}]"
            mapping[placeholder] = original
            reverse[original] = placeholder
        out.append(text[last:a])
        out.append(placeholder)
        last = b
    out.append(text[last:])
    return Redaction("".join(out), mapping)


class PIIStep:
    name = "pii"

    def run(self, db: Session, ctx: PipelineContext) -> StepResult:
        mapping: dict[str, str] = ctx.data.setdefault("pii_mapping", {})
        # Earlier messages that were never masked (e.g. seeded) are masked now, too.
        msgs = db.scalars(
            select(Message).where(Message.ticket_id == ctx.ticket.id,
                                  Message.direction != MessageDirection.internal_note)
            .order_by(Message.created_at)
        ).all()
        found: dict[str, int] = {}
        for msg in msgs:
            r = redact(msg.body, mapping)
            if msg.body_redacted is None or msg.id == ctx.message.id:
                msg.body_redacted = r.text
            if msg.id == ctx.message.id:
                found = r.counts
        db.flush()
        # Only counts go to the audit log, never values.
        return StepResult("masked" if found else "clean", details={"found": found})
