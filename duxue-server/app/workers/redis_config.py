import os
from pathlib import Path
from time import time_ns

from celery import Celery
from celery.signals import before_task_publish, heartbeat_sent, task_prerun

from app.bootstrap.settings import Settings


@before_task_publish.connect
def stamp_queue_time(headers=None, routing_key=None, **kwargs):
    if headers is not None and routing_key in ("celery", "solving"):
        headers["duxue_enqueued_ms"] = time_ns() // 1_000_000


@task_prerun.connect
def observe_queue_wait(task=None, **kwargs):
    from app.infrastructure.observability.telemetry import record_celery_wait

    request = task.request
    queue = (request.delivery_info or {}).get("routing_key")
    enqueued = (request.headers or {}).get("duxue_enqueued_ms")
    if queue not in ("celery", "solving") or type(enqueued) is not int or request.eta:
        return
    started = time_ns() // 1_000_000
    if 0 < enqueued <= started:
        record_celery_wait(queue=queue, duration_ms=started - enqueued)


@heartbeat_sent.connect
def touch_worker_heartbeat(**kwargs):
    # Piggyback on Celery's own heartbeat instead of importing the app in a probe.
    if os.getenv("OTEL_SERVICE_COMPONENT") in ("worker", "solving-worker"):
        Path("/tmp/duxue-worker-heartbeat").touch()


def create_celery_app(settings: Settings) -> Celery:
    app = Celery("duxue", broker=settings.redis_url, backend=settings.redis_url)
    app.conf.update(
        worker_prefetch_multiplier=1,
        broker_connection_retry_on_startup=True,
        result_expires=3600,
        broker_transport_options={"global_keyprefix": settings.redis_key_prefix},
        result_backend_transport_options={"global_keyprefix": settings.redis_key_prefix},
    )
    return app
