import logging
import uuid

log = logging.getLogger(__name__)


def enqueue_inbound(event_id: uuid.UUID) -> bool:
    """Queue an inbound event for the worker. A failure is not fatal: the row is already
    saved as 'received' and the periodic sweeper (pipeline.requeue_stale) picks it up."""
    from app.workers.tasks import process_inbound

    try:
        process_inbound.delay(str(event_id))
        return True
    except Exception:  # broker down, etc.
        log.warning("could not enqueue inbound event %s; sweeper will retry", event_id,
                    exc_info=True)
        return False
