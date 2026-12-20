'use client';

import { useRef, useCallback, useEffect } from 'react';
import { apiFetch } from '@/lib/api';

export interface QuestionBookmark {
  turn_index: number;
  timestamp: number;
  question_text: string;
}

export interface UseInterviewSessionRecorderOptions {
  sessionId: string;
  stream: MediaStream | null;
  enabled?: boolean;
}

interface PresignedRecordingTarget {
  uploadUrl: string;
  storageKey: string;
}

export function useInterviewSessionRecorder({
  sessionId,
  stream,
  enabled = true,
}: UseInterviewSessionRecorderOptions) {
  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const chunkIndexRef = useRef<number>(0);
  // One chunk upload at a time: a slow request must not pile up a backlog of
  // overlapping uploads that saturate the browser/network.
  const uploadQueueRef = useRef<Promise<void>>(Promise.resolve());
  const chunksRef = useRef<Blob[]>([]);
  const mimeTypeRef = useRef<string>('video/webm');
  const presignRef = useRef<PresignedRecordingTarget | null>(null);
  const startTimeRef = useRef<number | null>(null);
  const isRecordingRef = useRef<boolean>(false);
  const questionBookmarksRef = useRef<QuestionBookmark[]>([]);

  const getSupportedMimeType = useCallback((): string => {
    if (typeof window === 'undefined' || typeof MediaRecorder === 'undefined') {
      return 'video/webm';
    }
    const candidates = [
      'video/webm;codecs=vp8,opus',
      'video/webm;codecs=vp9,opus',
      'video/webm',
      'video/mp4',
    ];
    for (const mime of candidates) {
      if (MediaRecorder.isTypeSupported(mime)) {
        return mime;
      }
    }
    return 'video/webm';
  }, []);

  const sendChunkToServer = useCallback(
    async (chunkBlob: Blob, index: number) => {
      if (!sessionId || chunkBlob.size === 0) return;
      try {
        const formData = new FormData();
        formData.append('chunk', chunkBlob, `chunk_${index}.webm`);
        formData.append('chunkIndex', String(index));

        await apiFetch(`/api/interview/${sessionId}/recording/chunk`, {
          method: 'POST',
          body: formData,
        });
      } catch (err) {
        console.warn(`[SessionRecorder] Failed to upload chunk ${index}:`, err);
      }
    },
    [sessionId]
  );

  const requestPresignedUpload = useCallback(
    async (contentType: string) => {
      if (!sessionId) return;
      try {
        const res = await apiFetch(`/api/interview/${sessionId}/recording/presign`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ contentType }),
        });
        if (!res.ok) return;
        const data = await res.json();
        if (data?.mode === 'presigned_put' && data.uploadUrl && data.storageKey) {
          presignRef.current = {
            uploadUrl: data.uploadUrl,
            storageKey: data.storageKey,
          };
        }
      } catch {
        // Fallback smoothly to chunked upload when presigning is unavailable.
      }
    },
    [sessionId]
  );

  const startSessionRecording = useCallback(() => {
    if (!enabled || !sessionId || !stream || isRecordingRef.current) return;
    if (typeof window === 'undefined' || typeof MediaRecorder === 'undefined') return;

    try {
      if (stream.getTracks().length === 0) return;

      const mimeType = getSupportedMimeType();
      mimeTypeRef.current = mimeType;
      presignRef.current = null;
      chunksRef.current = [];
      void requestPresignedUpload(mimeType);

      const recorder = new MediaRecorder(stream, {
        mimeType,
        // 380 kbps video + 64 kbps audio keeps a 10-min session near 28 MB:
        // friendlier to Indian 4G uplinks and ~70% cheaper in R2 storage.
        videoBitsPerSecond: 380_000,
        audioBitsPerSecond: 64_000,
      });

      chunkIndexRef.current = 0;
      startTimeRef.current = Date.now();
      isRecordingRef.current = true;
      questionBookmarksRef.current = [];

      recorder.ondataavailable = (e) => {
        if (e.data && e.data.size > 0) {
          if (presignRef.current) {
            chunksRef.current.push(e.data);
          } else {
            const currentIndex = chunkIndexRef.current++;
            const blob = e.data;
            uploadQueueRef.current = uploadQueueRef.current
              .then(() => sendChunkToServer(blob, currentIndex))
              .catch(() => {});
          }
        }
      };

      recorder.onerror = (e) => {
        console.warn('[SessionRecorder] MediaRecorder error:', e);
      };

      recorder.start(10000);
      mediaRecorderRef.current = recorder;
    } catch (err) {
      console.warn('[SessionRecorder] Could not initialize MediaRecorder:', err);
      isRecordingRef.current = false;
    }
  }, [enabled, sessionId, stream, getSupportedMimeType, requestPresignedUpload, sendChunkToServer]);

  const recordQuestionBookmark = useCallback((turnIndex: number, questionText: string) => {
    const elapsedSeconds = startTimeRef.current
      ? Math.max(0, Math.round((Date.now() - startTimeRef.current) / 1000))
      : 0;

    questionBookmarksRef.current.push({
      turn_index: turnIndex,
      timestamp: elapsedSeconds,
      question_text: questionText.slice(0, 150),
    });
  }, []);

  const stopAndFinalizeRecording = useCallback(async (): Promise<string | null> => {
    if (!isRecordingRef.current || !sessionId) return null;
    isRecordingRef.current = false;

    const recorder = mediaRecorderRef.current;
    if (recorder && recorder.state !== 'inactive') {
      try {
        recorder.stop();
      } catch {}
    }
    mediaRecorderRef.current = null;

    const durationSeconds = startTimeRef.current
      ? Math.max(1, Math.round((Date.now() - startTimeRef.current) / 1000))
      : 0;

    try {
      await new Promise((resolve) => setTimeout(resolve, 600));

      let finalizedStorageKey: string | undefined;
      const target = presignRef.current;
      if (target && chunksRef.current.length > 0) {
        const blob = new Blob(chunksRef.current, { type: mimeTypeRef.current });
        const putRes = await fetch(target.uploadUrl, {
          method: 'PUT',
          headers: { 'Content-Type': mimeTypeRef.current },
          body: blob,
        });
        if (putRes.ok) {
          finalizedStorageKey = target.storageKey;
        } else {
          // Fallback: upload buffered chunks if direct R2 PUT failed.
          for (let i = 0; i < chunksRef.current.length; i += 1) {
            await sendChunkToServer(chunksRef.current[i], chunkIndexRef.current++);
          }
        }
        chunksRef.current = [];
      }

      const res = await apiFetch(`/api/interview/${sessionId}/recording/finalize`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          durationSeconds,
          questionBookmarks: questionBookmarksRef.current,
          ...(finalizedStorageKey ? { storageKey: finalizedStorageKey } : {}),
        }),
      });

      if (res.ok) {
        const data = await res.json();
        return data.playbackUrl || null;
      }
    } catch (err) {
      console.warn('[SessionRecorder] Finalize request error:', err);
    }
    return null;
  }, [sendChunkToServer, sessionId]);

  useEffect(() => {
    return () => {
      if (mediaRecorderRef.current && mediaRecorderRef.current.state !== 'inactive') {
        try {
          mediaRecorderRef.current.stop();
        } catch {}
      }
      mediaRecorderRef.current = null;
      chunksRef.current = [];
    };
  }, []);

  return {
    startSessionRecording,
    stopAndFinalizeRecording,
    recordQuestionBookmark,
    isRecording: isRecordingRef.current,
  };
}
