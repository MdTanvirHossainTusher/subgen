"""Object storage: a local directory (default; a Docker volume on the server) or any
S3-compatible bucket (OCI Object Storage, AWS S3, MinIO…).

Keys look like ``<user_id>/<job_id>/<file>``; they are always built by the server and checked here
so a key can never escape the storage root.
"""
from __future__ import annotations

import asyncio
import re
import shutil
from pathlib import Path
from typing import Protocol

from .settings import Settings, get_settings

_KEY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._ \-()\[\]]*(/[A-Za-z0-9][A-Za-z0-9._ \-()\[\]]*)*$")


def check_key(key: str) -> str:
    if not key or ".." in key.split("/") or not _KEY.match(key) or len(key) > 512:
        raise ValueError(f"invalid storage key: {key!r}")
    return key


def safe_filename(name: str, default: str = "video.mp4") -> str:
    """Basename only, with characters outside a conservative set replaced."""
    base = Path((name or "").replace("\\", "/")).name.strip()
    base = re.sub(r"[^A-Za-z0-9._ \-()\[\]]", "_", base).lstrip(".-_ ")
    return (base or default)[:200]


class Storage(Protocol):
    def local_path(self, key: str) -> Path | None: ...
    def exists(self, key: str) -> bool: ...
    def size(self, key: str) -> int: ...
    async def upload_from(self, src: Path, key: str) -> None: ...
    async def download_to(self, key: str, dest: Path) -> None: ...
    async def put_text(self, key: str, text: str) -> None: ...
    async def get_text(self, key: str) -> str: ...
    def delete_key(self, key: str) -> None: ...
    def delete_prefix(self, prefix: str) -> None: ...
    def presigned_get(self, key: str, filename: str) -> str | None: ...


class LocalStorage:
    def __init__(self, root: Path):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _abs(self, key: str) -> Path:
        path = (self.root / check_key(key)).resolve()
        if self.root not in path.parents and path != self.root:
            raise ValueError("key escapes storage root")
        return path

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
        await asyncio.to_thread(shutil.move, str(src), str(dest))

    async def download_to(self, key: str, dest: Path) -> None:
        dest.parent.mkdir(parents=True, exist_ok=True)
        await asyncio.to_thread(shutil.copy, str(self._abs(key)), str(dest))

    async def put_text(self, key: str, text: str) -> None:
        p = self._abs(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(p.suffix + ".tmp")
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(p)  # atomic: a download never sees a half-written file

    async def get_text(self, key: str) -> str:
        return self._abs(key).read_text(encoding="utf-8")

    def delete_key(self, key: str) -> None:
        self._abs(key).unlink(missing_ok=True)

    def delete_prefix(self, prefix: str) -> None:
        shutil.rmtree(self._abs(prefix), ignore_errors=True)

    def presigned_get(self, key: str, filename: str) -> str | None:
        return None


class S3Storage:
    """S3-compatible bucket. boto3 is imported lazily so local mode never needs it."""

    def __init__(self, s: Settings, url_ttl: int = 3600):
        import boto3

        self.bucket = s.s3_bucket
        self.url_ttl = url_ttl
        self._client = boto3.client(
            "s3",
            endpoint_url=s.s3_endpoint_url or None,
            region_name=s.s3_region or None,
            aws_access_key_id=s.s3_access_key or None,
            aws_secret_access_key=s.s3_secret_key or None,
        )

    def local_path(self, key: str) -> Path | None:
        return None

    def exists(self, key: str) -> bool:
        return self._head(key) is not None

    def _head(self, key: str):
        from botocore.exceptions import ClientError

        try:
            return self._client.head_object(Bucket=self.bucket, Key=check_key(key))
        except ClientError:
            return None

    def size(self, key: str) -> int:
        head = self._head(key)
        return int(head["ContentLength"]) if head else 0

    async def upload_from(self, src: Path, key: str) -> None:
        await asyncio.to_thread(self._client.upload_file, str(src), self.bucket, check_key(key))
        src.unlink(missing_ok=True)

    async def download_to(self, key: str, dest: Path) -> None:
        dest.parent.mkdir(parents=True, exist_ok=True)
        await asyncio.to_thread(self._client.download_file, self.bucket, check_key(key), str(dest))

    async def put_text(self, key: str, text: str) -> None:
        await asyncio.to_thread(lambda: self._client.put_object(
            Bucket=self.bucket, Key=check_key(key), Body=text.encode("utf-8"),
            ContentType="application/x-subrip"))

    async def get_text(self, key: str) -> str:
        obj = await asyncio.to_thread(self._client.get_object, Bucket=self.bucket, Key=check_key(key))
        return obj["Body"].read().decode("utf-8")

    def delete_key(self, key: str) -> None:
        self._client.delete_object(Bucket=self.bucket, Key=check_key(key))

    def delete_prefix(self, prefix: str) -> None:
        paginator = self._client.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=self.bucket, Prefix=check_key(prefix) + "/"):
            keys = [{"Key": o["Key"]} for o in page.get("Contents", [])]
            if keys:
                self._client.delete_objects(Bucket=self.bucket, Delete={"Objects": keys})

    def presigned_get(self, key: str, filename: str) -> str | None:
        return self._client.generate_presigned_url(
            "get_object",
            Params={"Bucket": self.bucket, "Key": check_key(key),
                    "ResponseContentDisposition": f'attachment; filename="{filename}"'},
            ExpiresIn=self.url_ttl,
        )


_storage: Storage | None = None


def get_storage() -> Storage:
    global _storage
    if _storage is None:
        s = get_settings()
        _storage = S3Storage(s) if s.s3_bucket else LocalStorage(s.data_dir)
    return _storage


def reset_storage() -> None:
    global _storage
    _storage = None
