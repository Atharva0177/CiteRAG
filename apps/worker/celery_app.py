"""P1-T05 Celery app factory (D-F02: Celery + Redis for ingestion jobs).

Broker comes from REDIS_URL (default localhost). Tests build the app with
eager=True so tasks run inline with no broker; task functions are also directly
callable, keeping everything offline-testable.
"""

from __future__ import annotations

import os

DEFAULT_BROKER = "redis://localhost:6379/0"


def create_celery_app(*, broker_url: str | None = None, eager: bool = False):
    from celery import Celery

    app = Celery(
        "citerag_worker",
        broker=broker_url or os.environ.get("REDIS_URL", DEFAULT_BROKER),
        include=["apps.worker.tasks.ingest"],
    )
    app.conf.update(
        task_serializer="json",
        result_serializer="json",
        accept_content=["json"],
        task_always_eager=eager,
        task_eager_propagates=False,
        worker_hijack_root_logger=False,
    )
    return app


app = create_celery_app()
