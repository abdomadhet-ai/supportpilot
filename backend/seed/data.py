"""Demo data for the 'demo' tenant. All of it is fictional."""

TENANT = {"name": "Demo Store", "slug": "demo"}

USERS = [
    {"email": "admin@demo.test", "full_name": "Mona Admin", "role": "admin", "team": None},
    {"email": "supervisor@demo.test", "full_name": "Karim Supervisor", "role": "supervisor",
     "team": "escalations"},
    {"email": "agent.billing@demo.test", "full_name": "Sara Billing", "role": "agent",
     "team": "billing"},
    {"email": "agent.tech@demo.test", "full_name": "Omar Tech", "role": "agent", "team": "tech"},
    {"email": "agent.logistics@demo.test", "full_name": "Laila Logistics", "role": "agent",
     "team": "logistics"},
    {"email": "agent.security@demo.test", "full_name": "Hany Security", "role": "agent",
     "team": "security"},
]

CUSTOMERS = [
    {"external_id": "C-001", "name": "أحمد محمود", "email": "ahmed@example.com",
     "phone": "+201001234567", "tier": "standard", "language": "ar"},
    {"external_id": "C-002", "name": "نورهان علي", "email": "nourhan@example.com",
     "phone": "+201112223334", "tier": "premium", "language": "ar"},
    {"external_id": "C-003", "name": "Youssef Hassan", "email": "youssef@example.com",
     "phone": "+201223334445", "tier": "vip", "language": "en"},
    {"external_id": "C-004", "name": "منى إبراهيم", "email": "mona.i@example.com",
     "phone": "+201554443332", "tier": "standard", "language": "ar"},
    {"external_id": "C-005", "name": "Emily Carter", "email": "emily@example.com",
     "phone": "+14165550101", "tier": "standard", "language": "en"},
    {"external_id": "C-006", "name": "مصطفى السيد", "email": "mostafa@example.com",
     "phone": "+201009998887", "tier": "vip", "language": "ar"},
    {"external_id": "C-007", "name": "هالة فؤاد", "email": "hala@example.com",
     "phone": "+201117776665", "tier": "premium", "language": "ar"},
    {"external_id": "C-008", "name": "James Miller", "email": "james@example.com",
     "phone": "+447700900123", "tier": "standard", "language": "en"},
]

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

# Tickets: customer, channel, subject, thread_key, messages (inbound unless noted).
# Left unclassified (status "new") so the pipeline from phases 2-5 processes them.
TICKETS = [
    {"customer": "C-001", "channel": "webchat", "subject": "فين الأوردر بتاعي؟",
     "thread_key": "chat-7781",
     "messages": ["السلام عليكم، طلبت أوردر رقم ORD-1001 من أسبوع ولسه موصلش، ممكن أعرف هو فين؟"]},
    {"customer": "C-005", "channel": "email", "subject": "Invoice for order ORD-1005",
     "thread_key": "<msg-5501@example.com>",
     "messages": ["Hi, I need a copy of the invoice for order ORD-1005 for my company records. "
                  "Thanks, Emily"]},
    {"customer": "C-003", "channel": "email", "subject": "Unacceptable - legal action",
     "thread_key": "<msg-3301@example.com>",
     "messages": ["This is the third time I'm writing about order ORD-1003. If I don't get my "
                  "money back by Friday I will forward this to my lawyer and file a complaint "
                  "with consumer protection."]},
    {"customer": "C-004", "channel": "webchat", "subject": "مش عارفة أدخل على حسابي",
     "thread_key": "chat-7790",
     "messages": ["مش عارفة أعمل لوج إن، بيقولي الباسورد غلط مع إني متأكدة منه"]},
    {"customer": "C-006", "channel": "email", "subject": "حد دخل على حسابي",
     "thread_key": "<msg-6601@example.com>",
     "messages": ["لقيت طلب اتعمل من حسابي وأنا ماعملتهوش، وفيه تغيير في الإيميل. "
                  "شكلهم سرقوا الحساب، أرجو الإيقاف فورًا."]},
    {"customer": "C-007", "channel": "api", "subject": "طلب استرداد",
     "thread_key": "api-req-1007",
     "messages": ["المنتج اللي وصلني في الأوردر ORD-1007 مكسور، عايزة أرجّعه وآخد فلوسي"]},
    {"customer": "C-008", "channel": "email", "subject": "Change delivery address",
     "thread_key": "<msg-8801@example.com>",
     "messages": ["Hello, can you change the delivery address for ORD-1008 to "
                  "14 Deansgate, Manchester M3 2BW? I moved last week."]},
    {"customer": "C-002", "channel": "webchat", "subject": "سؤال عن الشحن",
     "thread_key": "chat-7802",
     "messages": ["هو الشحن لإسكندرية بياخد قد إيه؟ وهل فيه شحن مجاني؟"]},
    {"customer": "C-005", "channel": "webchat", "subject": "App keeps crashing",
     "thread_key": "chat-7810",
     "messages": ["Your app crashes every time I open the cart on Android 15. Pretty annoying.",
                  "Still crashing after the update. Can I talk to a real person please?"]},
    {"customer": "C-001", "channel": "email", "subject": "اشتراك",
     "thread_key": "<msg-1102@example.com>",
     "messages": ["عايز ألغي الاشتراك الشهري بتاعي في Plus من الشهر الجاي"]},
]
