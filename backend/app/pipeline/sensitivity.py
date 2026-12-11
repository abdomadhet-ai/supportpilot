"""Step 4: decide whether a person must handle this ticket (no automatic reply).

Two independent signals, either one is enough:
- fixed keyword rules (Arabic incl. Egyptian dialect, and English), and
- the classifier's flags.
Plus tenant rules: refund above a limit, very negative VIP, repeat contact, low confidence.
"""

import re
import unicodedata
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import audit
from app.db.enums import Category, Sentiment, TicketStatus
from app.db.models import Escalation, Ticket
from app.pipeline.classify import ClassificationOutput
from app.pipeline.context import PipelineContext, StepResult

# Most important first: the first reason found becomes the escalation's reason_code.
REASON_ORDER = [
    "safety_risk", "violence_threat", "legal_threat", "fraud_or_account_takeover",
    "security_breach", "refund_over_limit", "vip_negative", "repeat_contact", "wants_human",
    "low_confidence",
]

KEYWORDS: dict[str, list[str]] = {
    "legal_threat": [
        "lawyer", "attorney", "sue", "suing", "lawsuit", "court", "legal action",
        "consumer protection", "regulator", "police report",
        "محامي", "محامى", "المحكمة", "محكمة", "قضية", "هرفع قضية", "حماية المستهلك",
        "جهاز حماية المستهلك", "محضر", "النيابة", "هبلغ عنكم", "هشتكيكم",
    ],
    "safety_risk": [
        "kill myself", "suicide", "end my life", "hurt myself", "want to die",
        "انتحر", "هنتحر", "هموت نفسي", "اموت نفسي", "اقتل نفسي", "عايز اموت",
    ],
    "violence_threat": [
        "i will kill you", "i'll kill you", "i will hurt you", "bomb",
        "هقتلك", "هموتك", "هقتلكم", "هاجي اضربك", "هولع فيكم",
    ],
    "fraud_or_account_takeover": [
        "hacked", "account was stolen", "stolen account", "unauthorized", "unauthorised",
        "didn't make this order", "did not make this order", "fraud", "scam",
        "اتهكر", "اتسرق", "سرقوا الحساب", "حد دخل على حسابي", "نصب", "احتيال",
        "ماعملتهوش", "معملتهوش", "مش انا اللي طلبت",
    ],
    "security_breach": [
        "data leak", "data breach", "vulnerability", "exposed data", "تسريب بيانات", "ثغرة",
    ],
    "wants_human": [
        "real person", "human agent", "talk to a human", "speak to a human", "talk to someone",
        "speak to a manager", "talk to a manager", "live agent",
        "عايز اكلم حد", "عايزة اكلم حد", "اكلم موظف", "موظف حقيقي", "حد بني ادم", "انسان حقيقي",
        "اكلم مدير", "عايز مدير",
    ],
}

_ARABIC_MARKS = re.compile(r"[ؐ-ًؚ-ٰٟۖ-ۭـ]")
_AR_LETTERS = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ة": "ه", "ى": "ي",
                             "ؤ": "و", "ئ": "ي"})
_WORDS = re.compile(r"[a-z0-9']+")


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).lower()
    text = _ARABIC_MARKS.sub("", text).translate(_AR_LETTERS)
    return " ".join(text.split())


def _is_latin(phrase: str) -> bool:
    return all(ord(ch) < 128 for ch in phrase)


_NORMALIZED = {reason: [normalize(k) for k in words] for reason, words in KEYWORDS.items()}


def keyword_reasons(text: str) -> set[str]:
    norm = normalize(text)
    words = " " + " ".join(_WORDS.findall(norm)) + " "
    found = set()
    for reason, phrases in _NORMALIZED.items():
        for p in phrases:
            # English: whole words only ("sue" must not match "issue").
            # Arabic: substring, because of attached prefixes (و، ف، ب، ال).
            hit = f" {p} " in words if _is_latin(p) else p in norm
            if hit:
                found.add(reason)
                break
    return found


def evaluate(ctx: PipelineContext, out: ClassificationOutput, text: str,
             similar_recent_tickets: int) -> dict[str, str]:
    """Return {reason: source} where source is 'rule', 'model' or 'both'."""
    s = ctx.settings
    reasons: dict[str, str] = {}

    def add(reason: str, source: str) -> None:
        prev = reasons.get(reason)
        reasons[reason] = source if prev in (None, source) else "both"

    for r in keyword_reasons(text):
        add(r, "rule")
    for flag, on in out.flags.model_dump().items():
        if on:
            add(flag, "model")

    if out.refund_amount is not None and out.refund_amount > s.refund_escalation_amount:
        add("refund_over_limit", "rule")
    if (out.sentiment == Sentiment.very_negative
            and ctx.customer.tier.value in s.negative_sentiment_escalation_tiers):
        add("vip_negative", "rule")
    if (ctx.data.get("inbound_message_count", 1) >= s.repeat_contact_threshold
            or similar_recent_tickets + 1 >= s.repeat_contact_threshold):
        add("repeat_contact", "rule")
    if out.confidence < s.escalation_min_confidence:
        add("low_confidence", "rule")
    return reasons


class SensitivityStep:
    name = "sensitivity"

    def run(self, db: Session, ctx: PipelineContext) -> StepResult:
        out: ClassificationOutput = ctx.data["classification"]
        ticket = ctx.ticket
        since = datetime.now(UTC) - timedelta(days=ctx.settings.repeat_contact_window_days)
        similar = 0
        if out.category != Category.general:
            similar = db.scalar(
                select(func.count()).select_from(Ticket).where(
                    Ticket.customer_id == ctx.customer.id, Ticket.id != ticket.id,
                    Ticket.category == out.category, Ticket.created_at >= since,
                )
            ) or 0

        # Keyword rules read the original text: placeholders could hide nothing relevant,
        # and this text never leaves our system.
        reasons = evaluate(ctx, out, ctx.message.body, similar)
        row = ctx.data["classification_row"]
        row.is_sensitive = bool(reasons)
        row.sensitivity_reasons = [f"{r}:{src}" for r, src in reasons.items()]
        ctx.data["escalation_reasons"] = reasons

        if not reasons:
            return StepResult("not_sensitive")

        ordered = sorted(reasons, key=REASON_ORDER.index)
        primary = ordered[0]
        team = ctx.settings.escalation_reason_teams.get(primary, ctx.settings.escalation_team)
        open_escalation = db.scalar(
            select(Escalation).where(Escalation.ticket_id == ticket.id,
                                     Escalation.resolved_at.is_(None))
        )
        if open_escalation is None:
            esc = Escalation(ticket_id=ticket.id, reason_code=primary,
                             reason_detail=", ".join(f"{r} ({reasons[r]})" for r in ordered),
                             summary=out.summary, team=team)
            db.add(esc)
            db.flush()
            audit.record(db, event="ticket.escalated", entity_type="escalation",
                         entity_id=esc.id, ticket_id=ticket.id,
                         payload={"reasons": reasons, "team": team})
        ticket.status = TicketStatus.escalated
        ticket.team = team
        ctx.data["escalated"] = True
        return StepResult("escalated", details={
            "reasons": reasons, "team": team, "new_escalation": open_escalation is None,
            "similar_recent_tickets": similar,
        })
