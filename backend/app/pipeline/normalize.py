"""Text clean-up for inbound messages: line endings, invisible characters, quoted replies."""

import unicodedata

# Lines that start the quoted previous message in common mail clients (en + ar).
_REPLY_HEADER_PREFIXES = ("-----original message-----", "________________________________")
_ZERO_WIDTH = dict.fromkeys(map(ord, "​‌‍﻿"), None)


def _is_reply_header(line: str) -> bool:
    s = line.strip().lower()
    if s.startswith(_REPLY_HEADER_PREFIXES):
        return True
    # "On Tue, 10 Dec 2026 at 10:00, X <x@y.com> wrote:"  /  "في ... كتب:"
    if s.startswith("on ") and s.endswith("wrote:"):
        return True
    if s.startswith("في ") and s.endswith("كتب:"):
        return True
    return False


def strip_quoted_reply(text: str) -> str:
    kept: list[str] = []
    for line in text.split("\n"):
        if _is_reply_header(line):
            break
        if line.lstrip().startswith(">"):
            continue
        kept.append(line)
    result = "\n".join(kept).strip()
    # Never return nothing: a message that is only a quote keeps its original text.
    return result or text.strip()


def clean_body(text: str, *, strip_quotes: bool) -> str:
    # NFC (not NFKC) so Arabic presentation forms and digits are left as the customer wrote them.
    text = unicodedata.normalize("NFC", text).translate(_ZERO_WIDTH)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if strip_quotes:
        text = strip_quoted_reply(text)
    lines = [line.rstrip() for line in text.split("\n")]
    # Collapse runs of blank lines to one.
    out: list[str] = []
    for line in lines:
        if line or (out and out[-1]):
            out.append(line)
    return "\n".join(out).strip()


def normalize_subject(subject: str | None) -> str:
    """'Re: Fwd: Order late' -> 'order late' (for matching replies to their ticket)."""
    s = (subject or "").strip()
    prefixes = ("re:", "fw:", "fwd:", "aw:", "رد:", "إعادة توجيه:")
    changed = True
    while changed:
        changed = False
        for p in prefixes:
            if s.lower().startswith(p):
                s = s[len(p):].strip()
                changed = True
    return " ".join(s.lower().split())


def normalize_phone(phone: str | None) -> str | None:
    if not phone:
        return None
    keep = "".join(ch for ch in phone if ch.isdigit() or ch == "+")
    return keep or None
