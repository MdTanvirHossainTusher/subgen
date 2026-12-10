"""Object-storage abstraction: local disk (dev) or S3 (scalable).

The pipeline and API talk to this interface only; they never know whether the
bytes live on a local volume or in an S3 bucket. Keys are POSIX-style paths,
always prefixed with the job id (e.g. ``a1b2c3/lecture.mp4``) so a whole job's
objects can be deleted by prefix.

Network calls (S3) are wrapped in ``asyncio.to_thread`` so they never block the
event loop; the local backend does the work synchronously and returns.
"""
from __future__ import annotations

import asyncio
import shutil
from pathlib import Path
from typing import Protocol


class Storage(Protocol):
    def local_path(self, key: str) -> Path | None:
        """Real on-disk path for a key, or None if not disk-backed (S3)."""
        ...

    def exists(self, key: str) -> bool: ...
    def size(self, key: str) -> int: ...
    async def upload_from(self, src: Path, key: str) -> None: ...
    async def download_to(self, key: str, dest: Path) -> None: ...
    async def put_text(self, key: str, text: str) -> None: ...
    async def get_text(self, key: str) -> str: ...
    def delete_key(self, key: str) -> None: ...
    def delete_prefix(self, prefix: str) -> None: ...

    # Presigned URLs let the browser upload/download straight to/from storage,
    # bypassing the API server. Return None when unsupported (local disk).
    def presigned_put(self, key: str, content_type: str) -> str | None: ...
    def presigned_get(self, key: str) -> str | None: ...
    async def list_srts(self) -> list[dict]: ...


class LocalStorage:
    """Files under a single root directory: ``<root>/<key>``."""

    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def _abs(self, key: str) -> Path:
        return self.root / key

    def local_path(self, key: str) -> Path | None:
        return self._abs(key)

    def exists(self, key: str) -> bool:
        return self._abs(key).exists()

    def size(self, key: str) -> int:
        p = self._abs(key)
        return p.stat().st_size if p.exists() else 0

    async def upload_from(self, src: Path, key: str) -> None:
        dest = self._abs(key)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dest))

    async def download_to(self, key: str, dest: Path) -> None:
        # Disk-backed, so callers usually use local_path() instead; provided
        # for interface completeness.
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(str(self._abs(key)), str(dest))

    async def put_text(self, key: str, text: str) -> None:
        p = self._abs(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")

    async def get_text(self, key: str) -> str:
        return self._abs(key).read_text(encoding="utf-8")

    def delete_key(self, key: str) -> None:
        self._abs(key).unlink(missing_ok=True)

    def delete_prefix(self, prefix: str) -> None:
        shutil.rmtree(self._abs(prefix), ignore_errors=True)

    def presigned_put(self, key: str, content_type: str) -> str | None:
        return None

    def presigned_get(self, key: str) -> str | None:
        return None

    async def list_srts(self) -> list[dict]:
        srts = []
        for p in self.root.rglob("*.srt"):
            key = p.relative_to(self.root).as_posix()
            srts.append({
                "key": key,
                "size": p.stat().st_size,
                "modified_at": p.stat().st_mtime
            })
        return sorted(srts, key=lambda x: x["modified_at"], reverse=True)


class S3Storage:
    """Objects in one S3 bucket. boto3 is imported lazily so local mode is clean."""

    def __init__(self, bucket: str, url_ttl: int = 3600):
        import boto3

        self.bucket = bucket
        self.url_ttl = url_ttl
        self._client = boto3.client("s3")

    def local_path(self, key: str) -> Path | None:
        return None

    def exists(self, key: str) -> bool:
        from botocore.exceptions import ClientError

        try:
            self._client.head_object(Bucket=self.bucket, Key=key)
            return True
        except ClientError:
            return False

    def size(self, key: str) -> int:
        from botocore.exceptions import ClientError

        try:
            head = self._client.head_object(Bucket=self.bucket, Key=key)
            return int(head["ContentLength"])
        except ClientError:
            return 0

    async def upload_from(self, src: Path, key: str) -> None:
        await asyncio.to_thread(
            self._client.upload_file, str(src), self.bucket, key
        )
        src.unlink(missing_ok=True)

    async def download_to(self, key: str, dest: Path) -> None:
        dest.parent.mkdir(parents=True, exist_ok=True)
        await asyncio.to_thread(
            self._client.download_file, self.bucket, key, str(dest)
        )

    async def put_text(self, key: str, text: str) -> None:
        await asyncio.to_thread(
            lambda: self._client.put_object(
                Bucket=self.bucket,
                Key=key,
                Body=text.encode("utf-8"),
                ContentType="application/x-subrip",
            )
        )

    async def get_text(self, key: str) -> str:
        obj = await asyncio.to_thread(
            self._client.get_object, Bucket=self.bucket, Key=key
        )
        return obj["Body"].read().decode("utf-8")

    def delete_key(self, key: str) -> None:
        self._client.delete_object(Bucket=self.bucket, Key=key)

    def delete_prefix(self, prefix: str) -> None:
        paginator = self._client.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=self.bucket, Prefix=prefix):
            keys = [{"Key": o["Key"]} for o in page.get("Contents", [])]
            if keys:
                self._client.delete_objects(
                    Bucket=self.bucket, Delete={"Objects": keys}
                )

    def presigned_put(self, key: str, content_type: str) -> str | None:
        return self._client.generate_presigned_url(
            "put_object",
            Params={"Bucket": self.bucket, "Key": key, "ContentType": content_type},
            ExpiresIn=self.url_ttl,
        )

    def presigned_get(self, key: str) -> str | None:
        return self._client.generate_presigned_url(
            "get_object",
            Params={"Bucket": self.bucket, "Key": key},
            ExpiresIn=self.url_ttl,
        )

    async def list_srts(self) -> list[dict]:
        def _fetch():
            paginator = self._client.get_paginator("list_objects_v2")
            srts = []
            for page in paginator.paginate(Bucket=self.bucket):
                for obj in page.get("Contents", []):
                    key = obj["Key"]
                    if key.endswith(".srt"):
                        srts.append({
                            "key": key,
                            "size": obj["Size"],
                            "modified_at": obj["LastModified"].timestamp()
                        })
            return sorted(srts, key=lambda x: x["modified_at"], reverse=True)
        return await asyncio.to_thread(_fetch)
