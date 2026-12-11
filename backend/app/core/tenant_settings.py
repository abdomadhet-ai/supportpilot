"""Typed view of `tenants.settings`. Missing keys fall back to these defaults."""

from pydantic import BaseModel, Field

from app.db.enums import Category


class TenantSettings(BaseModel):
    # Auto-send only when the draft's confidence is at least this and the category is allowed.
    auto_send_min_confidence: float = Field(default=0.85, ge=0, le=1)
    auto_send_categories: list[Category] = [Category.shipping, Category.general]
    # Escalate refund/compensation requests above this amount (tenant currency).
    refund_escalation_amount: float = 500
    # Escalate when the same unresolved issue comes back this many times.
    repeat_contact_threshold: int = 3
    # Minimum relevance for a KB result to count as a usable source.
    kb_min_relevance: float = 0.35
    # Which team receives tickets of each category; escalations go to "escalations".
    category_teams: dict[str, str] = {
        "billing": "billing",
        "refund": "billing",
        "technical": "tech",
        "account_access": "tech",
        "shipping": "logistics",
        "complaint": "escalations",
        "general": "general",
    }
    escalation_team: str = "escalations"
    # Some escalation reasons go to a specialised team instead of escalation_team.
    escalation_reason_teams: dict[str, str] = {
        "fraud_or_account_takeover": "security",
        "security_breach": "security",
    }
    # Escalate when the classifier is less sure than this.
    escalation_min_confidence: float = Field(default=0.6, ge=0, le=1)
    # Very negative sentiment from these tiers is escalated.
    negative_sentiment_escalation_tiers: list[str] = ["vip", "premium"]
    # Earlier tickets of the same category within this many days count as repeat contact.
    repeat_contact_window_days: int = 14
    default_currency: str = "EGP"


def load(raw: dict | None) -> TenantSettings:
    return TenantSettings.model_validate(raw or {})
