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
