/**
 * Binary framing for the agent audio channel (protocol v1).
 *
 * Header (10 bytes, big-endian): kind(1) | version(1) | seq(uint32) | ts_ms(uint32)
 * Payload: mono 16 kHz PCM16 little-endian.
 *
 * Mirrors `backend/agent_runtime/protocol.py`.
 */

export const AGENT_PROTOCOL_VERSION = 1;
export const AGENT_HEADER_BYTES = 10;
export const AGENT_PCM_SAMPLE_RATE = 16_000;
export const AGENT_FRAME_MS = 20;
export const AGENT_FRAME_SAMPLES = (AGENT_PCM_SAMPLE_RATE * AGENT_FRAME_MS) / 1000;

export const AGENT_KIND_AUDIO_IN = 1;
export const AGENT_KIND_AUDIO_OUT = 2;

export interface AgentAudioFrame {
  kind: number;
  version: number;
  seq: number;
  tsMs: number;
  pcm: Int16Array;
}

const VALID_KINDS = new Set([AGENT_KIND_AUDIO_IN, AGENT_KIND_AUDIO_OUT]);

/** Encode one PCM16 frame for the WebSocket. */
export function encodeAudioFrame(
  kind: number,
  seq: number,
  pcm: Int16Array,
  tsMs: number = Date.now(),
): ArrayBuffer {
  if (!VALID_KINDS.has(kind)) throw new Error(`unknown audio kind: ${kind}`);
  if (!pcm || pcm.length === 0) throw new Error('audio frame has no payload');
  const buffer = new ArrayBuffer(AGENT_HEADER_BYTES + pcm.byteLength);
  const view = new DataView(buffer);
  view.setUint8(0, kind);
  view.setUint8(1, AGENT_PROTOCOL_VERSION);
  view.setUint32(2, seq >>> 0);
  view.setUint32(6, tsMs >>> 0);
  new Uint8Array(buffer, AGENT_HEADER_BYTES).set(
    new Uint8Array(pcm.buffer, pcm.byteOffset, pcm.byteLength),
  );
  return buffer;
}

/** Decode one agent frame; returns null for anything malformed. */
export function decodeAudioFrame(raw: ArrayBuffer): AgentAudioFrame | null {
  if (!(raw instanceof ArrayBuffer) || raw.byteLength <= AGENT_HEADER_BYTES) return null;
  const view = new DataView(raw);
  const kind = view.getUint8(0);
  const version = view.getUint8(1);
  if (version !== AGENT_PROTOCOL_VERSION || !VALID_KINDS.has(kind)) return null;
  const seq = view.getUint32(2);
  const tsMs = view.getUint32(6);
  const pcmBytes = new Uint8Array(raw, AGENT_HEADER_BYTES);
  // Copy into an aligned Int16Array (byte offset may not be 2-aligned).
  const pcm = new Int16Array(pcmBytes.byteLength / 2);
  for (let i = 0; i < pcm.length; i += 1) {
    pcm[i] = (pcmBytes[i * 2] | (pcmBytes[i * 2 + 1] << 8)) << 16 >> 16;
  }
  return { kind, version, seq, tsMs, pcm };
}
