"""Runtime configuration and backend wiring.

SubGen runs in one of two modes, selected by the ``SUBGEN_BACKEND`` env var:

* ``local`` (default) — everything on one box: files on local disk, jobs in
  process memory, transcription run inline via asyncio. Zero AWS needed. This
  is what the test suite and `docker compose up` use.

* ``aws`` — horizontally scalable: video/SRT in S3, job state in DynamoDB, work
  dispatched through SQS to a separate auto-scaling worker fleet. The API
  process stays stateless so you can run many copies behind a load balancer.

Nothing here imports boto3 at module load; the AWS objects import it lazily so
local mode has no AWS dependency at runtime.
"""
from __future__ import annotations

import os
from pathlib import Path


def backend() -> str:
    return os.environ.get("SUBGEN_BACKEND", "local").lower()


def data_dir() -> Path:
    return Path(os.environ.get("SUBGEN_DATA_DIR", "/tmp/subgen-data"))


def s3_bucket() -> str:
    return os.environ.get("SUBGEN_S3_BUCKET", "")


def ddb_table() -> str:
    return os.environ.get("SUBGEN_DDB_TABLE", "subgen-jobs")


def sqs_queue_url() -> str:
    return os.environ.get("SUBGEN_SQS_QUEUE_URL", "")


def get_storage():
    """Return the object-storage backend for the current mode."""
    from .storage import LocalStorage, S3Storage

    if backend() == "aws":
        bucket = s3_bucket()
        if not bucket:
            raise RuntimeError("SUBGEN_S3_BUCKET is required when SUBGEN_BACKEND=aws")
        return S3Storage(bucket)
    return LocalStorage(data_dir())


def get_store(storage):
    """Return the job-metadata store for the current mode."""
    from .store import DynamoJobStore, InMemoryJobStore

    if backend() == "aws":
        return DynamoJobStore(ddb_table())
    return InMemoryJobStore(storage)


def get_queue(storage, store):
    """Return the work dispatcher for the current mode."""
    from .queue import InlineQueue, SqsQueue

    if backend() == "aws":
        url = sqs_queue_url()
        if not url:
            raise RuntimeError("SUBGEN_SQS_QUEUE_URL is required when SUBGEN_BACKEND=aws")
        return SqsQueue(url)
    return InlineQueue(storage, store)
