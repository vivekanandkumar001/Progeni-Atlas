"""Recording/object storage: local disk now, S3-compatible when configured.

The Flask app already serves recordings through an authenticated range route.
This adapter is the storage seam for moving bytes off the app host without
changing callers:

* ``LocalObjectStore`` - default, keeps today's local-disk behaviour.
* ``S3ObjectStore`` - S3/R2/MinIO via an injected client (boto3 is imported
  only when actually configured).

Environment:
    RECORDINGS_S3_BUCKET / RECORDINGS_S3_PREFIX / AWS_REGION  -> S3 store
    RECORDINGS_DIR                                           -> local root
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Protocol


class ObjectStore(Protocol):
    def put(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> str: ...

    def get(self, key: str) -> bytes | None: ...

    def delete(self, key: str) -> bool: ...

    def url(self, key: str, expires: int = 900) -> str | None: ...


class LocalObjectStore:
    """Filesystem-backed store confined to one root directory."""

    def __init__(self, root: str | Path):
        self.root = Path(root).expanduser().resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        candidate = (self.root / str(key)).resolve()
        if candidate != self.root and self.root not in candidate.parents:
            raise ValueError("object key escapes the storage root")
        return candidate

    def put(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> str:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path.as_uri()

    def get(self, key: str) -> bytes | None:
        path = self._path(key)
        return path.read_bytes() if path.is_file() else None

    def delete(self, key: str) -> bool:
        path = self._path(key)
        if path.is_file():
            path.unlink()
            return True
        return False

    def url(self, key: str, expires: int = 900) -> str | None:
        # Local recordings are served by the authenticated range route.
        return None


class S3ObjectStore:
    """S3-compatible store (AWS S3, Cloudflare R2, MinIO)."""

    def __init__(self, bucket: str, *, client=None, prefix: str = "", region: str | None = None):
        if not str(bucket or "").strip():
            raise ValueError("bucket is required")
        if client is None:
            import boto3  # lazy: only when S3 is configured

            client = boto3.client("s3", region_name=region)
        self.bucket = str(bucket)
        self.client = client
        self.prefix = str(prefix or "").strip("/")

    def _key(self, key: str) -> str:
        return f"{self.prefix}/{key}" if self.prefix else str(key)

    def put(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> str:
        object_key = self._key(key)
        self.client.put_object(
            Bucket=self.bucket, Key=object_key, Body=data, ContentType=content_type
        )
        return f"s3://{self.bucket}/{object_key}"

    def get(self, key: str) -> bytes | None:
        try:
            response = self.client.get_object(Bucket=self.bucket, Key=self._key(key))
        except Exception as exc:  # provider-specific ClientError, kept dependency-free
            error = getattr(exc, "response", {}) or {}
            code = str((error.get("Error") or {}).get("Code") or getattr(exc, "code", ""))
            if code in ("NoSuchKey", "404", "NotFound"):
                return None
            raise
        return response["Body"].read()

    def delete(self, key: str) -> bool:
        self.client.delete_object(Bucket=self.bucket, Key=self._key(key))
        return True

    def url(self, key: str, expires: int = 900) -> str | None:
        return self.client.generate_presigned_url(
            "get_object",
            Params={"Bucket": self.bucket, "Key": self._key(key)},
            ExpiresIn=int(expires),
        )


def store_from_env(env: dict | None = None, *, s3_client=None) -> ObjectStore:
    """Pick S3 when a bucket is configured, otherwise keep local disk."""
    values = env if env is not None else os.environ
    bucket = str(values.get("RECORDINGS_S3_BUCKET") or "").strip()
    if bucket:
        return S3ObjectStore(
            bucket,
            client=s3_client,
            prefix=str(values.get("RECORDINGS_S3_PREFIX") or ""),
            region=str(values.get("AWS_REGION") or values.get("RECORDINGS_S3_REGION") or "") or None,
        )
    root = values.get("RECORDINGS_DIR") or Path(__file__).resolve().parents[2] / "recordings"
    return LocalObjectStore(root)
