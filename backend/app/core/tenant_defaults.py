"""What every new workspace starts with: channels, SLA grid and action policies.

Used by sign-up and by the demo seed, so both start from the same defaults.
"""

from sqlalchemy.orm import Session

from app.db.enums import ChannelType, CustomerTier, PolicyMode, Priority
from app.db.models import ActionPolicy, Channel, SLAPolicy

CHANNELS = [
    {"type": "email", "name": "Support email"},
    {"type": "webchat", "name": "Website chat"},
    {"type": "api", "name": "Public API / webhook"},
]

# (tier, priority) -> (first response minutes, resolution minutes)
SLA = {
    "standard": {
        "low": (1440, 4320), "medium": (480, 2880), "high": (120, 1440), "urgent": (60, 480)
    },
    "premium": {"low": (720, 2880), "medium": (240, 1440), "high": (60, 720), "urgent": (30, 240)},
    "vip": {"low": (240, 1440), "medium": (120, 720), "high": (30, 360), "urgent": (15, 120)},
}

ACTION_POLICIES = [
    {"tool": "lookup_order_status", "mode": "auto", "limits": {}},
    {"tool": "lookup_customer_account", "mode": "auto", "limits": {}},
    {"tool": "resend_invoice", "mode": "auto", "limits": {}},
    {"tool": "reset_password_link", "mode": "auto", "limits": {"requires_identity_check": True}},
    {"tool": "update_shipping_address", "mode": "approval", "limits": {}},
    {"tool": "issue_refund", "mode": "approval",
     "limits": {"forbidden_above": 5000, "approver_roles": ["supervisor", "admin"]}},
    {"tool": "cancel_subscription", "mode": "approval", "limits": {}},
    {"tool": "close_ticket", "mode": "auto", "limits": {"requires_customer_confirmation": True}},
]


def provision(db: Session) -> dict[str, Channel]:
    """Create the defaults in the current tenant (set_tenant first). Channels get no ingest
    key: an admin creates one in Settings -> Channels, and it is shown only once."""
    channels = {}
    for ch in CHANNELS:
        channel = Channel(type=ChannelType(ch["type"]), name=ch["name"])
        db.add(channel)
        channels[ch["type"]] = channel
    for tier, by_priority in SLA.items():
        for priority, (first, resolution) in by_priority.items():
            db.add(SLAPolicy(customer_tier=CustomerTier(tier), priority=Priority(priority),
                             first_response_minutes=first, resolution_minutes=resolution))
    for p in ACTION_POLICIES:
        db.add(ActionPolicy(tool=p["tool"], mode=PolicyMode(p["mode"]), limits=p["limits"]))
    db.flush()
    return channels
