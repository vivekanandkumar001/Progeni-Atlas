import pytest
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services import recording_service


def test_recording_chunk_save_and_finalize(tmp_path):
    # Mock recordings directory to temp
    original_dir = recording_service.RECORDINGS_DIR
    recording_service.RECORDINGS_DIR = str(tmp_path)

    try:
        session_id = "test-session-rec-123"

        # Save 2 chunks
        chunk1 = b"WEB_HEADER_DATA_11111"
        chunk2 = b"_CHUNK_DATA_22222"

        res1 = recording_service.save_recording_chunk(session_id, 0, chunk1)
        assert res1["success"] is True
        assert res1["chunkIndex"] == 0

        res2 = recording_service.save_recording_chunk(session_id, 1, chunk2)
        assert res2["success"] is True
        assert res2["chunkIndex"] == 1

        # Finalize
        fin_res = recording_service.finalize_recording(
            session_id,
            duration_seconds=45.5,
            question_bookmarks=[{"turn_index": 1, "timestamp": 5.0, "question_text": "Tell me about yourself"}]
        )
        assert fin_res["success"] is True
        assert fin_res["playbackUrl"] == f"/api/interview/{session_id}/recording/stream"

        # Check merged file
        final_file = os.path.join(str(tmp_path), f"{session_id}.webm")
        assert os.path.exists(final_file)
        with open(final_file, "rb") as f:
            content = f.read()
        assert content == chunk1 + chunk2

        # Check stream response
        resp = recording_service.stream_recording_response(session_id)
        assert resp.status_code == 200
        assert resp.headers["Accept-Ranges"] == "bytes"

        # Check range request
        range_resp = recording_service.stream_recording_response(session_id, "bytes=0-9")
        assert range_resp.status_code == 206
        assert range_resp.headers["Content-Range"].startswith("bytes 0-9/")

        # Test purge
        purge_res = recording_service.purge_session_recording(session_id)
        assert purge_res["success"] is True
        assert purge_res["purged"] is True
        assert not os.path.exists(final_file)
    finally:
        recording_service.RECORDINGS_DIR = original_dir


class FakeStore:
    def __init__(self):
        self.objects = {}

    def put(self, key, data, content_type="application/octet-stream"):
        self.objects[key] = data
        return key

    def get(self, key):
        return self.objects.get(key)

    def delete(self, key):
        return self.objects.pop(key, None) is not None

    def url(self, key, expires=900):
        return f"https://s3.test/{key}"


def test_recording_uses_object_store_when_configured(tmp_path, monkeypatch):
    monkeypatch.setattr(recording_service, "RECORDINGS_DIR", str(tmp_path))
    store = FakeStore()
    monkeypatch.setattr(recording_service, "_object_store", lambda: store)
    session_id = "s3-session-1"
    chunk1, chunk2 = b"HEADER", b"BODY"
    recording_service.save_recording_chunk(session_id, 0, chunk1)
    recording_service.save_recording_chunk(session_id, 1, chunk2)

    result = recording_service.finalize_recording(session_id)
    assert result["success"] is True
    assert result["storage"] == "s3"
    assert result["playbackUrl"] == f"https://s3.test/recordings/{session_id}.webm"
    assert store.objects[f"recordings/{session_id}.webm"] == chunk1 + chunk2

    # Local file gone -> reads fall back to the object store, ranges included.
    os.remove(os.path.join(str(tmp_path), f"{session_id}.webm"))
    full = recording_service.stream_recording_response(session_id)
    assert full.status_code == 200 and full.get_data() == chunk1 + chunk2
    ranged = recording_service.stream_recording_response(session_id, "bytes=0-5")
    assert ranged.status_code == 206
    assert ranged.get_data() == (chunk1 + chunk2)[:6]

    purged = recording_service.purge_session_recording(session_id)
    assert purged["success"] is True
    assert purged["deleted_files"] == 1
    assert store.objects == {}
