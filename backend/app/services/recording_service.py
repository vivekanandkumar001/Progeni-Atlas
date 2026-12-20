import os
import re
import glob
import tempfile
import logging
from flask import Response, redirect

logger = logging.getLogger("progeni_atlas.services.recording")


def _ensure_writable_dir(path: str) -> bool:
    """Verify directory exists and is writable; returns False on read-only/ephemeral hosts."""
    try:
        os.makedirs(path, exist_ok=True)
        probe = os.path.join(path, ".write_test")
        with open(probe, "w", encoding="utf-8") as f:
            f.write("ok")
        if os.path.exists(probe):
            os.remove(probe)
        return True
    except (OSError, PermissionError):
        return False


def _resolve_recordings_dir() -> str:
    """Resolve recordings directory from RECORDING_DIR env var or core.constants.RECORDING_DIR,
    falling back to /tmp/progeni_recordings if the preferred directory is not writable."""
    env_dir = (os.environ.get("RECORDING_DIR") or "").strip()
    if env_dir:
        preferred = os.path.abspath(env_dir)
    else:
        try:
            from core.constants import RECORDING_DIR as CONST_RECORDING_DIR
            preferred = os.path.abspath(CONST_RECORDING_DIR)
        except Exception:
            preferred = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "recordings"))

    if _ensure_writable_dir(preferred):
        return preferred

    fallback = os.path.join(
        "/tmp" if os.name == "posix" else tempfile.gettempdir(),
        "progeni_recordings",
    )
    try:
        os.makedirs(fallback, exist_ok=True)
    except Exception as e:
        logger.warning("[RecordingService] Could not create fallback recordings dir %s: %s", fallback, e)
    return os.path.abspath(fallback)


RECORDINGS_DIR = _resolve_recordings_dir()


def _storage_key(clean_id: str) -> str:
    return f"recordings/{clean_id}.webm"


def _object_store():
    """S3-compatible store when configured; None keeps the local-disk path."""
    try:
        from app.services.object_store import S3ObjectStore, store_from_env

        store = store_from_env()
        return store if isinstance(store, S3ObjectStore) else None
    except Exception as exc:  # missing boto3/credentials must not break recording
        logger.warning("[RecordingService] Object storage unavailable: %s", exc)
        return None


def get_presigned_recording_url(session_id: str, expires: int = 900) -> str | None:
    """Mint a short-lived R2/S3 presigned GET URL for recording playback."""
    clean_id = _safe_session_id(session_id)
    if not clean_id:
        return None
    store = _object_store()
    if store is None:
        return None
    return store.url(_storage_key(clean_id), expires=expires)


def create_presigned_recording_upload(
    session_id: str, *, content_type: str = "video/webm", expires: int = 900
) -> dict | None:
    """Mint a direct presigned PUT URL so browsers upload recordings straight to R2/S3."""
    clean_id = _safe_session_id(session_id)
    if not clean_id:
        return None
    store = _object_store()
    if store is None:
        return None
    key = _storage_key(clean_id)
    upload_url = store.presign_put(key, content_type=content_type, expires=expires)
    if not upload_url:
        return None
    return {
        "uploadUrl": upload_url,
        "storageKey": key,
        "storage": "s3",
        "expiresInSeconds": int(expires),
    }


def _safe_session_id(session_id: str) -> str:
    """Sanitize session_id to prevent path traversal."""
    if session_id is None:
        return ""
    return re.sub(r"[^a-zA-Z0-9_\-]", "", str(session_id).strip())


def save_recording_chunk(session_id: str, chunk_index: int, chunk_bytes: bytes) -> dict:
    """Saves a binary chunk of the interview recording to disk."""
    clean_id = _safe_session_id(session_id)
    if not clean_id or not chunk_bytes:
        return {"success": False, "error": "Invalid session_id or empty chunk payload"}

    try:
        idx = int(chunk_index)
    except (TypeError, ValueError):
        return {"success": False, "error": "Invalid chunk_index"}
    if idx < 0:
        return {"success": False, "error": "Invalid negative chunk_index"}

    base_dir = os.path.abspath(RECORDINGS_DIR)
    parts_dir = os.path.abspath(os.path.join(base_dir, f"{clean_id}_parts"))
    if not parts_dir.startswith(base_dir + os.sep):
        return {"success": False, "error": "Invalid recording path"}
    os.makedirs(parts_dir, exist_ok=True)

    chunk_filename = f"part_{idx:05d}.webm"
    chunk_path = os.path.join(parts_dir, chunk_filename)

    with open(chunk_path, "wb") as f:
        f.write(chunk_bytes)

    return {
        "success": True,
        "chunkIndex": idx,
        "bytesWritten": len(chunk_bytes),
        "chunkPath": chunk_filename
    }


def finalize_recording(
    session_id: str,
    duration_seconds: float = 0.0,
    question_bookmarks: list = None,
    *,
    storage_key: str | None = None,
) -> dict:
    """Concatenate local chunks or finalize an already-uploaded presigned R2/S3 recording."""
    clean_id = _safe_session_id(session_id)
    if not clean_id:
        return {"success": False, "error": "Invalid session ID"}

    expected_key = _storage_key(clean_id)
    playback_url = f"/api/interview/{clean_id}/recording/stream"
    storage_fields: dict = {}
    file_size = 0

    if storage_key:
        if str(storage_key).strip() != expected_key:
            return {"success": False, "error": "Invalid recording storage key for session"}
        store = _object_store()
        if store is None:
            return {"success": False, "error": "Object storage is not configured"}
        storage_fields = {
            "recording_storage": "s3",
            "recording_storage_key": expected_key,
        }
        playback_url = store.url(expected_key) or playback_url
    else:
        parts_dir = os.path.join(RECORDINGS_DIR, f"{clean_id}_parts")
        final_path = os.path.join(RECORDINGS_DIR, f"{clean_id}.webm")

        if os.path.exists(parts_dir):
            part_files = sorted(glob.glob(os.path.join(parts_dir, "part_*.webm")))
            if part_files:
                with open(final_path, "wb") as outfile:
                    for part_file in part_files:
                        try:
                            with open(part_file, "rb") as infile:
                                outfile.write(infile.read())
                        except Exception as e:
                            print(f"[RecordingService] Error reading part {part_file}: {e}")

                for part_file in part_files:
                    try:
                        os.remove(part_file)
                    except Exception:
                        pass
                try:
                    os.rmdir(parts_dir)
                except Exception:
                    pass

        if not os.path.exists(final_path):
            return {"success": False, "error": "No recording chunks found to finalize"}

        file_size = os.path.getsize(final_path)

        # Durable copy when S3/R2 is configured: upload and delete local assembly buffer.
        store = _object_store()
        if store is not None:
            try:
                with open(final_path, "rb") as handle:
                    store.put(expected_key, handle.read(), "video/webm")
                storage_fields = {
                    "recording_storage": "s3",
                    "recording_storage_key": expected_key,
                }
                playback_url = store.url(expected_key) or playback_url
                try:
                    os.remove(final_path)
                except OSError:
                    pass
            except Exception as exc:
                logger.warning("[RecordingService] Object storage upload failed: %s", exc)

    # Persist in MongoDB
    try:
        from core.db import get_mongo_db
        db = get_mongo_db()
        if db is not None:
            update_data = {
                "playback_url": playback_url,
                "recording_url": playback_url,
                "recording_status": "available",
                "recording_file_size": file_size,
                "recording_mime_type": "video/webm",
                **storage_fields,
            }
            if duration_seconds > 0:
                update_data["duration_seconds"] = duration_seconds
                update_data["durationSeconds"] = duration_seconds
            if question_bookmarks:
                update_data["question_bookmarks"] = question_bookmarks

            db.interview_sessions.update_one(
                {"$or": [{"id": clean_id}, {"_id": clean_id}, {"session_id": clean_id}]},
                {"$set": update_data}
            )
    except Exception as e:
        print(f"[RecordingService] Database update warning: {e}")

    return {
        "success": True,
        "playbackUrl": playback_url,
        "fileSizeBytes": file_size,
        "durationSeconds": duration_seconds,
        "status": "available",
        "storage": storage_fields.get("recording_storage", "local"),
    }


def get_recording_path(session_id: str) -> str | None:
    """Returns absolute file path if recording exists on disk."""
    clean_id = _safe_session_id(session_id)
    if not clean_id:
        return None
    target = os.path.join(RECORDINGS_DIR, f"{clean_id}.webm")
    if os.path.isfile(target):
        return target
    # Fallback to mp4
    mp4_target = os.path.join(RECORDINGS_DIR, f"{clean_id}.mp4")
    if os.path.isfile(mp4_target):
        return mp4_target
    return None


def _bytes_response(data: bytes, mime_type: str, range_header: str | None) -> Response:
    """Range-capable response over an in-memory object (S3 fallback path)."""
    file_size = len(data)
    if not range_header:
        resp = Response(data, status=200, mimetype=mime_type)
        resp.headers["Content-Length"] = str(file_size)
        resp.headers["Accept-Ranges"] = "bytes"
        resp.headers["Cache-Control"] = "private, max-age=3600"
        return resp

    range_match = re.search(r"bytes=(\d+)-(\d*)", range_header)
    if not range_match:
        resp = Response("Invalid range request", status=416)
        resp.headers["Content-Range"] = f"bytes */{file_size}"
        return resp

    start = int(range_match.group(1))
    end = int(range_match.group(2)) if range_match.group(2) else file_size - 1
    if start >= file_size or end >= file_size or start > end:
        resp = Response(status=416)
        resp.headers["Content-Range"] = f"bytes */{file_size}"
        return resp

    payload = data[start:end + 1]
    resp = Response(payload, status=206, mimetype=mime_type)
    resp.headers["Content-Range"] = f"bytes {start}-{end}/{file_size}"
    resp.headers["Content-Length"] = str(len(payload))
    resp.headers["Accept-Ranges"] = "bytes"
    resp.headers["Cache-Control"] = "private, max-age=3600"
    return resp


def stream_recording_response(session_id: str, range_header: str | None = None) -> Response:
    """Redirect to presigned R2/S3 URL when configured, avoiding Flask RAM buffering."""
    clean_id = _safe_session_id(session_id)
    store = _object_store()
    if store is not None and clean_id:
        presigned = store.url(_storage_key(clean_id))
        if presigned:
            resp = redirect(presigned, code=302)
            resp.headers["Cache-Control"] = "private, no-store"
            return resp

    file_path = get_recording_path(session_id)
    if not file_path or not os.path.exists(file_path):
        return Response('{"error": "Recording file not found on server"}', status=404, mimetype="application/json")

    file_size = os.path.getsize(file_path)
    mime_type = "video/webm" if file_path.endswith(".webm") else "video/mp4"

    if not range_header:
        # Full file stream
        def generate():
            with open(file_path, "rb") as f:
                while chunk := f.read(64 * 1024):
                    yield chunk

        resp = Response(generate(), status=200, mimetype=mime_type)
        resp.headers["Content-Length"] = str(file_size)
        resp.headers["Accept-Ranges"] = "bytes"
        resp.headers["Cache-Control"] = "private, max-age=3600"
        return resp

    # Parse byte range header, e.g. "bytes=0-1048575"
    range_match = re.search(r"bytes=(\d+)-(\d*)", range_header)
    if not range_match:
        resp = Response("Invalid range request", status=416)
        resp.headers["Content-Range"] = f"bytes */{file_size}"
        return resp

    start = int(range_match.group(1))
    end = int(range_match.group(2)) if range_match.group(2) else file_size - 1
    if start >= file_size or end >= file_size or start > end:
        resp = Response(status=416)
        resp.headers["Content-Range"] = f"bytes */{file_size}"
        return resp

    length = end - start + 1

    def generate_range():
        with open(file_path, "rb") as f:
            f.seek(start)
            bytes_left = length
            while bytes_left > 0:
                chunk_size = min(64 * 1024, bytes_left)
                data = f.read(chunk_size)
                if not data:
                    break
                bytes_left -= len(data)
                yield data

    resp = Response(generate_range(), status=206, mimetype=mime_type)
    resp.headers["Content-Range"] = f"bytes {start}-{end}/{file_size}"
    resp.headers["Content-Length"] = str(length)
    resp.headers["Accept-Ranges"] = "bytes"
    resp.headers["Cache-Control"] = "private, max-age=3600"
    return resp


def purge_session_recording(session_id: str) -> dict:
    """
    Permanently erases recorded interview audio/video binaries and chunk parts from disk.
    Enforces compliance with DPDP Act 2023 Sec 12 and GDPR Art 17 Right to Erasure.
    """
    clean_id = _safe_session_id(session_id)
    if not clean_id:
        return {"success": False, "error": "Invalid session ID", "purged": False}

    deleted_count = 0
    for ext in ("webm", "mp4"):
        final_path = os.path.join(RECORDINGS_DIR, f"{clean_id}.{ext}")
        if os.path.exists(final_path):
            try:
                os.remove(final_path)
                deleted_count += 1
            except Exception as e:
                print(f"[RecordingService] Error removing final recording {final_path}: {e}")

    parts_dir = os.path.join(RECORDINGS_DIR, f"{clean_id}_parts")
    if os.path.exists(parts_dir):
        part_files = glob.glob(os.path.join(parts_dir, "*"))
        for pf in part_files:
            try:
                os.remove(pf)
                deleted_count += 1
            except Exception:
                pass
        try:
            os.rmdir(parts_dir)
        except Exception:
            pass

    store = _object_store()
    if store is not None:
        try:
            if store.delete(_storage_key(clean_id)):
                deleted_count += 1
        except Exception as e:
            logger.warning("[RecordingService] Error removing stored recording: %s", e)

    return {"success": True, "purged": True, "deleted_files": deleted_count}

