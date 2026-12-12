"""P3 object storage seam: local safety and S3-compatible client calls."""
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services.object_store import (  # noqa: E402
    LocalObjectStore,
    S3ObjectStore,
    store_from_env,
)


def test_local_store_roundtrip_and_root_confinement(tmp_path: Path):
    store = LocalObjectStore(tmp_path / "recordings")
    location = store.put("session-1/part-0.webm", b"abc", "audio/webm")
    assert location.startswith("file://")
    assert store.get("session-1/part-0.webm") == b"abc"
    assert store.url("session-1/part-0.webm") is None
    assert store.delete("session-1/part-0.webm") is True
    assert store.get("session-1/part-0.webm") is None
    assert store.delete("missing") is False

    with pytest.raises(ValueError):
        store.put("../escape.txt", b"nope")


class FakeBody:
    def __init__(self, data: bytes):
        self.data = data

    def read(self) -> bytes:
        return self.data


class MissingKey(Exception):
    response = {"Error": {"Code": "NoSuchKey"}}


class FakeS3:
    def __init__(self):
        self.objects = {}
        self.calls = []

    def put_object(self, **kwargs):
        self.calls.append(("put", kwargs))
        self.objects[kwargs["Key"]] = kwargs["Body"]

    def get_object(self, Bucket, Key):
        if Key not in self.objects:
            raise MissingKey()
        return {"Body": FakeBody(self.objects[Key])}

    def delete_object(self, Bucket, Key):
        self.calls.append(("delete", Key))
        self.objects.pop(Key, None)

    def generate_presigned_url(self, operation, Params, ExpiresIn):
        return f"https://s3.test/{Params['Key']}?expires={ExpiresIn}"


def test_s3_store_with_injected_client():
    client = FakeS3()
    store = S3ObjectStore("bucket", client=client, prefix="recordings")

    assert store.put("s1/part-0.webm", b"data", "audio/webm") == "s3://bucket/recordings/s1/part-0.webm"
    assert client.objects["recordings/s1/part-0.webm"] == b"data"
    assert store.get("s1/part-0.webm") == b"data"
    assert store.get("missing.webm") is None
    assert store.url("s1/part-0.webm", expires=60) == "https://s3.test/recordings/s1/part-0.webm?expires=60"
    assert store.delete("s1/part-0.webm") is True
    assert store.get("s1/part-0.webm") is None


def test_store_from_env_prefers_s3_when_bucket_is_set(tmp_path: Path):
    client = FakeS3()
    s3 = store_from_env({"RECORDINGS_S3_BUCKET": "bucket", "RECORDINGS_S3_PREFIX": "rec"}, s3_client=client)
    assert isinstance(s3, S3ObjectStore)

    local = store_from_env({"RECORDINGS_DIR": str(tmp_path / "local")})
    assert isinstance(local, LocalObjectStore)
    assert local.root == (tmp_path / "local").resolve()
