from celery import Celery

from app.config import get_settings

settings = get_settings()

celery_app = Celery(
    "supportpilot",
    broker=settings.redis_url,
    backend=settings.redis_url,
    include=["app.workers.tasks"],
)
celery_app.conf.update(
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    result_expires=3600,
    beat_schedule={
        "requeue-stale-inbound": {"task": "pipeline.requeue_stale", "schedule": 60.0},
    },
)


@celery_app.task(name="system.ping")
def ping() -> str:
    return "pong"
