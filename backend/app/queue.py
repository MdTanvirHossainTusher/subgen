"""Work dispatch: run inline (local) or hand off to SQS (scalable).

Both expose the same ``enqueue(msg)`` call. In local mode the job runs in the
API process's event loop; in AWS mode the message goes to SQS and a separate
worker fleet picks it up, which is what lets processing scale independently of
the API.
"""
from __future__ import annotations

import asyncio
import json
import logging

from .runner import run_job
from .storage import Storage
from .store import JobStore

logger = logging.getLogger("subgen.queue")


class InlineQueue:
    """Run the job in-process via asyncio. Fine for one box / dev / tests."""

    def __init__(self, storage: Storage, store: JobStore):
        self.storage = storage
        self.store = store
        self._tasks: set[asyncio.Task] = set()

    def enqueue(self, msg: dict) -> None:
        task = asyncio.create_task(run_job(msg, self.storage, self.store))
        # Keep a reference so the task isn't garbage-collected mid-flight.
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)


class SqsQueue:
    """Publish the job to SQS; the worker fleet consumes it. boto3 is lazy."""

    def __init__(self, queue_url: str):
        import boto3

        self.queue_url = queue_url
        self._client = boto3.client("sqs")

    def enqueue(self, msg: dict) -> None:
        self._client.send_message(
            QueueUrl=self.queue_url, MessageBody=json.dumps(msg)
        )
