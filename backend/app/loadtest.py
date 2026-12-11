"""Queue load test: `make loadtest` (python -m app.loadtest --n 1000).

Creates (or resets) a separate tenant 'loadtest' with one web-chat channel, then POSTs N
messages to the real ingest endpoint from many concurrent senders: several messages per
chat session (threading), customers shared across sessions (customer matching, per-sender
lock) and ~2% webhook retries with the same message_id (dedup). It waits until the workers
have processed every event and then checks the invariants in the database.

What it measures is the system around the model: ingest latency, queue throughput, locks,
dedup and failures. Run the workers with LLM_PROVIDER=fake (and FAKE_LLM_LATENCY_MS to mimic
the API) to avoid paying for N real calls; see README "Load test".
"""

import argparse
import random
import time
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import httpx
from sqlalchemy import delete, func, select

from app.core import ingest_keys
from app.db.enums import ChannelType, InboundStatus
from app.db.models import Channel, Customer, InboundEvent, Message, Tenant, Ticket
from app.db.session import SessionLocal
from app.db.tenancy import set_tenant

SLUG = "loadtest"
QUESTIONS = [
    "Where is my order ORD-{n:04d}?", "How long does shipping to Giza take?",
    "فين الأوردر بتاعي ORD-{n:04d}؟", "عايز أرجع المنتج، إزاي؟", "I forgot my password",
    "ممكن نسخة من الفاتورة؟", "Do you ship to Aswan?", "The app keeps crashing",
]


def setup(n_rate: int) -> tuple[uuid.UUID, uuid.UUID, str]:
    with SessionLocal() as db:
        old = db.scalar(select(Tenant).where(Tenant.slug == SLUG))
        if old:
            db.execute(delete(Tenant).where(Tenant.id == old.id))
            db.commit()
        tenant = Tenant(name="Load test", slug=SLUG, settings={})
        db.add(tenant)
        db.flush()
        set_tenant(db, tenant.id)
        channel = Channel(type=ChannelType.webchat, name="Load chat",
                          config={"rate_limit_per_minute": n_rate})
        key = ingest_keys.new_key()
        ingest_keys.set_key(channel, key)
        db.add(channel)
        db.commit()
        return tenant.id, channel.id, key


def build_messages(n: int, seed: int = 7) -> list[dict]:
    rnd = random.Random(seed)
    sessions = max(1, n // 3)
    customers = max(1, n // 5)
    msgs = []
    for i in range(n):
        s = rnd.randrange(sessions)
        c = s % customers  # several sessions per customer
        text = rnd.choice(QUESTIONS).format(n=1000 + i % 8)
        msgs.append({"session_id": f"lt-{s}", "message_id": f"lt-msg-{i}",
                     "visitor": {"id": f"LT-{c}", "email": f"lt{c}@example.com"},
                     "text": f"{text} (#{i})"})
    # Webhook retries: the same message delivered twice.
    retries = [dict(rnd.choice(msgs)) for _ in range(max(1, n // 50))]
    batch = msgs + retries
    rnd.shuffle(batch)
    return batch


def send_all(base: str, channel_id: uuid.UUID, key: str, batch: list[dict],
             concurrency: int) -> tuple[list[float], Counter]:
    latencies: list[float] = []
    codes: Counter = Counter()
    url = f"{base}/api/v1/ingest/{channel_id}"

    def send(payload: dict) -> None:
        with httpx.Client(timeout=30) as client:
            for attempt in range(30):
                t0 = time.perf_counter()
                r = client.post(url, json=payload, headers={"X-Ingest-Key": key})
                codes[r.status_code] += 1
                if r.status_code != 429:
                    latencies.append((time.perf_counter() - t0) * 1000)
                    return
                time.sleep(min(2 ** attempt * 0.25, 5))  # back off like a webhook sender

    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        list(pool.map(send, batch))
    return latencies, codes


def pct(values: list[float], p: float) -> float:
    s = sorted(values)
    return s[min(len(s) - 1, int(len(s) * p))] if s else 0.0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=1000)
    ap.add_argument("--concurrency", type=int, default=50)
    ap.add_argument("--base", default="http://api:8000")
    ap.add_argument("--timeout", type=int, default=1800, help="seconds to wait for workers")
    args = ap.parse_args()

    tenant_id, channel_id, key = setup(n_rate=args.n * 10)
    batch = build_messages(args.n)
    unique = {m["message_id"] for m in batch}
    print(f"Sending {len(batch)} requests ({len(unique)} unique messages, "
          f"{len(batch) - len(unique)} retries) with {args.concurrency} senders...")

    t0 = time.perf_counter()
    lat, codes = send_all(args.base, channel_id, key, batch, args.concurrency)
    ingest_s = time.perf_counter() - t0
    print(f"ingest: {ingest_s:.1f}s, {len(batch) / ingest_s:.0f} req/s accepted; "
          f"HTTP {dict(codes)}; latency p50 {pct(lat, .5):.0f} ms, p95 {pct(lat, .95):.0f} ms, "
          f"p99 {pct(lat, .99):.0f} ms")

    with SessionLocal() as db:
        set_tenant(db, tenant_id)
        deadline = time.time() + args.timeout
        while True:
            counts = dict(db.execute(select(InboundEvent.status, func.count())
                                     .group_by(InboundEvent.status)).all())
            done = counts.get(InboundStatus.processed, 0) + counts.get(InboundStatus.failed, 0)
            total = sum(counts.values())
            print(f"  t+{time.perf_counter() - t0:5.0f}s  processed {done}/{total}", flush=True)
            if done >= total or time.time() > deadline:
                break
            time.sleep(10)
            db.expire_all()
        total_s = time.perf_counter() - t0

        events = db.scalars(select(InboundEvent)).all()
        e2e = [(e.processed_at - e.created_at).total_seconds() for e in events
               if e.processed_at]
        failed = [e for e in events if e.status == InboundStatus.failed]
        sessions = {m["session_id"] for m in batch}
        customers = {m["visitor"]["id"] for m in batch}
        n_msgs = db.scalar(select(func.count()).select_from(Message)) or 0
        n_tickets = db.scalar(select(func.count()).select_from(Ticket)) or 0
        n_customers = db.scalar(select(func.count()).select_from(Customer)) or 0
        dup_customers = db.scalar(select(func.count()).select_from(
            select(Customer.external_id).group_by(Customer.external_id)
            .having(func.count() > 1).subquery())) or 0

    print(f"\nprocessing: all done in {total_s:.0f}s "
          f"({len(e2e) / total_s:.1f} events/s end to end)")
    print(f"event latency (received -> processed): p50 {pct(e2e, .5):.1f}s, "
          f"p95 {pct(e2e, .95):.1f}s, max {max(e2e, default=0):.1f}s")
    checks = {
        "every event processed": not failed and len(e2e) == len(events),
        f"messages == unique messages ({len(unique)})": n_msgs == len(unique),
        f"tickets == chat sessions ({len(sessions)})": n_tickets == len(sessions),
        f"customers == distinct visitors ({len(customers)})": n_customers == len(customers),
        "no duplicate customers": dup_customers == 0,
    }
    print(f"  events {len(events)} (failed {len(failed)}), messages {n_msgs}, "
          f"tickets {n_tickets}, customers {n_customers}")
    for name, ok in checks.items():
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}")
    if failed:
        print("  first errors:", Counter(e.error.split(":")[0] for e in failed).most_common(3))
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
