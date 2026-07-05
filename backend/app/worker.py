"""SQS worker: the scalable half of SubGen (SUBGEN_BACKEND=aws).

Long-polls the job queue, runs each job's full pipeline (ffmpeg + transcription
with the user's API key), writes the SRT to S3, and updates job state in
DynamoDB. Deletes the message only on success so a crash mid-job lets SQS
redeliver it after the visibility timeout; repeated failures land in the DLQ.

Run many of these behind an SQS-depth autoscaling policy to process thousands of
videos concurrently. Start with:  ``python -m app.worker``
"""
from __future__ import annotations

import asyncio
import json
import logging
import signal

from . import config
from .runner import run_job

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("subgen.worker")

_stop = False


def _request_stop(*_a) -> None:
    global _stop
    _stop = True
    logger.info("Shutdown requested; finishing in-flight message then exiting.")


async def _handle(body: str, storage, store) -> None:
    msg = json.loads(body)
    logger.info("Processing job %s (engine=%s)", msg.get("job_id"), msg.get("engine"))
    await run_job(msg, storage, store)


def main() -> None:
    import boto3

    if config.backend() != "aws":
        raise SystemExit("Worker requires SUBGEN_BACKEND=aws")
    queue_url = config.sqs_queue_url()
    if not queue_url:
        raise SystemExit("SUBGEN_SQS_QUEUE_URL is required")

    storage = config.get_storage()
    store = config.get_store(storage)
    sqs = boto3.client("sqs")

    signal.signal(signal.SIGTERM, _request_stop)
    signal.signal(signal.SIGINT, _request_stop)
    logger.info("Worker started; polling %s", queue_url)

    while not _stop:
        resp = sqs.receive_message(
            QueueUrl=queue_url,
            MaxNumberOfMessages=1,
            WaitTimeSeconds=20,          # long poll: cheap idle
            VisibilityTimeout=900,        # 15 min to process one job
        )
        for message in resp.get("Messages", []):
            try:
                asyncio.run(_handle(message["Body"], storage, store))
                sqs.delete_message(
                    QueueUrl=queue_url, ReceiptHandle=message["ReceiptHandle"]
                )
            except Exception:  # noqa: BLE001 - leave message for redelivery/DLQ
                logger.exception("Message failed; leaving for redelivery")

    logger.info("Worker stopped.")


if __name__ == "__main__":
    main()
