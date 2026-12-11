"""Two workers handling two messages of one conversation at the same time."""

import threading

from sqlalchemy import create_engine, delete, func, select
from sqlalchemy.orm import Session

from app.api.ingest import dedup_key
from app.channels.registry import get_adapter
from app.db.enums import ChannelType
from app.db.models import Customer, InboundEvent, Tenant, Ticket
from app.pipeline.runner import process_inbound_event
from tests.conftest import TEST_DB_URL, make_channel, make_tenant


def test_parallel_messages_from_new_sender_make_one_customer_and_one_ticket(engine):
    # Real commits on separate connections (not the rolled-back test transaction).
    eng = create_engine(TEST_DB_URL, pool_size=4)
    with Session(eng) as s:
        tenant, _ = make_tenant(s, "race")
        ch, _ = make_channel(s, tenant, ChannelType.webchat)
        ids = []
        for i in range(2):
            msg = get_adapter(ch.type).parse({"session_id": "s1", "text": f"m{i}",
                                              "visitor": {"email": "race@example.com"}})
            ev = InboundEvent(tenant_id=tenant.id, channel_id=ch.id,
                              dedup_key=dedup_key(ch.id, msg), payload=msg.model_dump(mode="json"))
            s.add(ev)
            s.flush()
            ids.append(ev.id)
        s.commit()
        tenant_id = tenant.id

    barrier = threading.Barrier(2)
    errors = []

    def work(eid):
        try:
            with Session(eng) as s:
                barrier.wait()
                process_inbound_event(s, eid)
        except Exception as e:  # pragma: no cover
            errors.append(e)

    threads = [threading.Thread(target=work, args=(i,)) for i in ids]
    [t.start() for t in threads]
    [t.join() for t in threads]

    try:
        assert errors == []
        with Session(eng) as s:
            for model in (Customer, Ticket):
                n = s.scalar(select(func.count()).select_from(model)
                             .where(model.tenant_id == tenant_id))
                assert n == 1, model.__name__
    finally:
        with Session(eng) as s:
            s.execute(delete(Tenant).where(Tenant.id == tenant_id))
            s.commit()
        eng.dispose()
