/**
 * Browser PCM capture: microphone -> AudioWorklet -> Int16 16 kHz frames.
 *
 * Replaces the MediaRecorder/blob upload path for the realtime agent. The
 * worklet itself lives in `public/worklets/pcm-capture-processor.js`.
 */

export const PCM_SAMPLE_RATE = 16_000;
export const PCM_FRAME_MS = 20;

export interface PcmCaptureHandle {
  stop: () => Promise<void>;
}

export interface PcmCaptureOptions {
  targetSampleRate?: number;
  frameMs?: number;
  onFrame: (pcm: Int16Array) => void;
  onError?: (error: Error) => void;
}

type AudioContextCtor = typeof AudioContext;

function getAudioContextCtor(): AudioContextCtor | null {
  if (typeof window === 'undefined') return null;
  return window.AudioContext || (window as Window & { webkitAudioContext?: AudioContextCtor }).webkitAudioContext || null;
}

/** True when AudioWorklet capture can run in this browser. */
export function isPcmCaptureSupported(): boolean {
  const Ctor = getAudioContextCtor();
  return Boolean(Ctor && typeof (window as Window & { AudioWorkletNode?: unknown }).AudioWorkletNode !== 'undefined');
}

export async function startPcmCapture(
  stream: MediaStream,
  options: PcmCaptureOptions,
): Promise<PcmCaptureHandle> {
  const Ctor = getAudioContextCtor();
  if (!Ctor || !stream) {
    throw new Error('PCM capture is not supported in this browser');
  }
  const context = new Ctor({ latencyHint: 'interactive' });
  try {
    await context.audioWorklet.addModule('/worklets/pcm-capture-processor.js');
    const source = context.createMediaStreamSource(stream);
    const node = new AudioWorkletNode(context, 'pcm-capture-processor', {
      numberOfInputs: 1,
      numberOfOutputs: 0,
      processorOptions: {
        targetSampleRate: options.targetSampleRate ?? PCM_SAMPLE_RATE,
        frameMs: options.frameMs ?? PCM_FRAME_MS,
      },
    });
    node.port.onmessage = (event: MessageEvent<Int16Array>) => {
      if (event.data instanceof Int16Array) options.onFrame(event.data);
    };
    node.onprocessorerror = () => options.onError?.(new Error('PCM capture processor failed'));
    source.connect(node);
    if (context.state === 'suspended') await context.resume();
    return {
      stop: async () => {
        node.port.onmessage = null;
        try { node.disconnect(); } catch { /* already disconnected */ }
        try { source.disconnect(); } catch { /* already disconnected */ }
        await context.close();
      },
    };
  } catch (error) {
    await context.close().catch(() => undefined);
    throw error;
  }
}

/** Convert an Int16 frame to Float32 in [-1, 1] (used by playback/tests). */
export function pcm16ToFloat32(pcm: Int16Array): Float32Array {
  const out = new Float32Array(pcm.length);
  for (let i = 0; i < pcm.length; i += 1) out[i] = pcm[i] / 0x8000;
  return out;
}
