"""Analyse tickets that have no classification yet (e.g. the seeded demo tickets), and
retry inbound messages that failed (e.g. received before OPENAI_API_KEY was set).

    python -m app.pipeline.backfill            # enqueue for the worker
    python -m app.pipeline.backfill --sync     # run here and print results
"""

import sys

from sqlalchemy import select

from app.db.enums import InboundStatus, MessageDirection
from app.db.models import InboundEvent, Message, Tenant, Ticket
from app.db.session import SessionLocal
from app.db.tenancy import set_tenant
from app.kb.indexing import index_document, pending_documents
from app.llm.base import LLMNotConfigured
from app.llm.factory import get_llm
from app.pipeline.runner import analyse_message, process_inbound_event


def pending_messages(db) -> list[tuple]:
    """(tenant_id, latest inbound message id) for every unclassified ticket."""
    out = []
    for ticket in db.scalars(select(Ticket).where(Ticket.category.is_(None))
                             .order_by(Ticket.created_at)):
        latest = db.scalar(
            select(Message).where(Message.ticket_id == ticket.id,
                                  Message.direction == MessageDirection.inbound)
            .order_by(Message.created_at.desc()).limit(1)
        )
        if latest:
            out.append((ticket.tenant_id, latest.id))
    return out


def index_pending_kb() -> None:
    """Index KB documents still pending (e.g. seeded) so answers can cite them."""
    with SessionLocal() as db:
        tenant_ids = db.scalars(select(Tenant.id)).all()
    total = 0
    for tid in tenant_ids:
        with SessionLocal() as db:
            set_tenant(db, tid)
            for doc in pending_documents(db):
                if doc.raw_text:
                    total += 1
                    print(f"  indexed {index_document(db, doc):2} chunk(s): {doc.title}")
            db.commit()
    print(f"{total} KB document(s) indexed")


def retry_failed_events(sync: bool) -> None:
    with SessionLocal() as db:
        ids = db.scalars(select(InboundEvent.id).where(
            InboundEvent.status == InboundStatus.failed).order_by(InboundEvent.created_at)).all()
    print(f"{len(ids)} failed inbound message(s) to retry")
    for event_id in ids:
        if sync:
            with SessionLocal() as db:
                try:
                    process_inbound_event(db, event_id)
                    print(f"  retried {event_id}: ok")
                except Exception as e:
                    print(f"  retried {event_id}: failed again ({type(e).__name__})")
        else:
            from app.workers.tasks import process_inbound

            process_inbound.delay(str(event_id))


def main() -> None:
    sync = "--sync" in sys.argv
    try:
        get_llm()
    except LLMNotConfigured as e:
        sys.exit(f"Cannot analyse: {e}. Add it to .env, then: docker compose up -d api worker")
    index_pending_kb()
    retry_failed_events(sync)
    with SessionLocal() as db:
        todo = pending_messages(db)
    print(f"{len(todo)} unclassified ticket(s)")
    for tenant_id, message_id in todo:
        if sync:
            with SessionLocal() as db:
                ctx = analyse_message(db, tenant_id, message_id, allow_auto_send=False)
                t = ctx.ticket
                reasons = ",".join(ctx.data.get("escalation_reasons", {})) or "-"
                print(f"  {t.category.value:15} {t.priority.value:7} {t.status.value:10} "
                      f"escalation={reasons:30} {t.subject[:50]}")
        else:
            from app.workers.tasks import analyse_message_task

            analyse_message_task.delay(str(tenant_id), str(message_id), False)
    if not sync:
        print("Enqueued; the worker will process them.")


if __name__ == "__main__":
    main()
