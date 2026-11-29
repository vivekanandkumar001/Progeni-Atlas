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

export function useInterviewSessionRecorder({
  sessionId,
  stream,
  enabled = true,
}: UseInterviewSessionRecorderOptions) {
  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const chunkIndexRef = useRef<number>(0);
  const startTimeRef = useRef<number | null>(null);
  const isRecordingRef = useRef<boolean>(false);
  const questionBookmarksRef = useRef<QuestionBookmark[]>([]);

  // Find best supported video MIME type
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

  const startSessionRecording = useCallback(() => {
    if (!enabled || !sessionId || !stream || isRecordingRef.current) return;
    if (typeof window === 'undefined' || typeof MediaRecorder === 'undefined') return;

    try {
      // Must have at least audio or video track
      if (stream.getTracks().length === 0) return;

      const mimeType = getSupportedMimeType();
      const recorder = new MediaRecorder(stream, {
        mimeType,
        videoBitsPerSecond: 1_200_000, // 1.2 Mbps for smooth 720p without bloat
        audioBitsPerSecond: 128_000,
      });

      chunkIndexRef.current = 0;
      startTimeRef.current = Date.now();
      isRecordingRef.current = true;
      questionBookmarksRef.current = [];

      recorder.ondataavailable = (e) => {
        if (e.data && e.data.size > 0) {
          const currentIndex = chunkIndexRef.current++;
          void sendChunkToServer(e.data, currentIndex);
        }
      };

      recorder.onerror = (e) => {
        console.warn('[SessionRecorder] MediaRecorder error:', e);
      };

      // Emit timeslice chunk every 10 seconds (10,000ms)
      recorder.start(10000);
      mediaRecorderRef.current = recorder;
    } catch (err) {
      console.warn('[SessionRecorder] Could not initialize MediaRecorder:', err);
      isRecordingRef.current = false;
    }
  }, [enabled, sessionId, stream, getSupportedMimeType, sendChunkToServer]);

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
      // Wait 600ms so the last timeslice chunk finishes uploading
      await new Promise((resolve) => setTimeout(resolve, 600));

      const res = await apiFetch(`/api/interview/${sessionId}/recording/finalize`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          durationSeconds,
          questionBookmarks: questionBookmarksRef.current,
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
  }, [sessionId]);

  // Clean up on unmount
  useEffect(() => {
    return () => {
      if (mediaRecorderRef.current && mediaRecorderRef.current.state !== 'inactive') {
        try {
          mediaRecorderRef.current.stop();
        } catch {}
      }
      mediaRecorderRef.current = null;
    };
  }, []);

  return {
    startSessionRecording,
    stopAndFinalizeRecording,
    recordQuestionBookmark,
    isRecording: isRecordingRef.current,
  };
}
