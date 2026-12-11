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


def enqueue_kb_index(tenant_id: uuid.UUID, document_id: uuid.UUID) -> bool:
    """Queue (re)indexing of a KB document. If the broker is down the document stays
    'pending' and `make analyse` (or the next reindex) picks it up."""
    from app.workers.tasks import index_kb_document

    try:
        index_kb_document.delay(str(tenant_id), str(document_id))
        return True
    except Exception:
        log.warning("could not enqueue KB indexing for %s", document_id, exc_info=True)
        return False


def enqueue_analysis(tenant_id: uuid.UUID, message_id: uuid.UUID,
                     allow_auto_send: bool = False) -> bool:
    """Re-run analysis and drafting for a stored message (the 'regenerate' button)."""
    from app.workers.tasks import analyse_message_task

    try:
        analyse_message_task.delay(str(tenant_id), str(message_id), allow_auto_send)
        return True
    except Exception:
        log.warning("could not enqueue analysis for %s", message_id, exc_info=True)
        return False
