/**
 * Phase 2 frontend unit tests - pure audio helpers.
 *
 * No DOM, no WebSocket: binary framing and jitter-buffer behavior only.
 */
import { test } from 'node:test';
import assert from 'node:assert/strict';

import {
  AGENT_HEADER_BYTES,
  AGENT_KIND_AUDIO_IN,
  AGENT_KIND_AUDIO_OUT,
  decodeAudioFrame,
  encodeAudioFrame,
} from '../interview/audio/agentFrames';
import { JitterBuffer } from '../interview/audio/jitterBuffer';

const framePcm = () => new Int16Array(320).map((_, i) => (i % 1000) - 500);

test('audio frame encodes and decodes back to the same PCM', () => {
  const pcm = framePcm();
  const raw = encodeAudioFrame(AGENT_KIND_AUDIO_IN, 42, pcm, 1234);
  assert.equal(raw.byteLength, AGENT_HEADER_BYTES + pcm.byteLength);
  const frame = decodeAudioFrame(raw);
  assert.ok(frame);
  assert.equal(frame.kind, AGENT_KIND_AUDIO_IN);
  assert.equal(frame.seq, 42);
  assert.equal(frame.tsMs, 1234);
  assert.deepEqual(Array.from(frame.pcm), Array.from(pcm));
});

test('decode rejects malformed frames', () => {
  assert.equal(decodeAudioFrame(new ArrayBuffer(4)), null);
  const raw = encodeAudioFrame(AGENT_KIND_AUDIO_OUT, 1, framePcm());
  const badVersion = new Uint8Array(raw.slice(0));
  badVersion[1] = 99;
  assert.equal(decodeAudioFrame(badVersion.buffer), null);
});

test('jitter buffer prebuffers, then plays in order', () => {
  const buffer = new JitterBuffer({ targetMs: 60, frameMs: 20, gapTimeoutMs: 100 });
  for (let seq = 0; seq < 3; seq += 1) {
    assert.equal(buffer.push({ seq, pcm: new Int16Array(320) }, 0), true);
  }
  // 3 frames = 60 ms target reached -> playable immediately.
  assert.equal(buffer.pull(0)?.seq, 0);
  assert.equal(buffer.pull(0)?.seq, 1);
  assert.equal(buffer.pull(0)?.seq, 2);
  assert.equal(buffer.pull(0), null);
  assert.equal(buffer.stats().played, 3);
});

test('jitter buffer drops duplicates and reorders', () => {
  const buffer = new JitterBuffer({ targetMs: 20 });
  assert.equal(buffer.push({ seq: 1, pcm: new Int16Array(1) }, 0), true);
  assert.equal(buffer.push({ seq: 1, pcm: new Int16Array(1) }, 0), false);
  assert.equal(buffer.push({ seq: 0, pcm: new Int16Array(1) }, 0), true); // late first frame
  assert.equal(buffer.pull(0)?.seq, 0);
  assert.equal(buffer.pull(0)?.seq, 1);
  const stats = buffer.stats();
  assert.equal(stats.duplicates, 1);
});

test('jitter buffer skips a gap after the timeout', () => {
  const buffer = new JitterBuffer({ targetMs: 20, gapTimeoutMs: 100 });
  buffer.push({ seq: 0, pcm: new Int16Array(1) }, 0);
  buffer.push({ seq: 5, pcm: new Int16Array(1) }, 0);
  assert.equal(buffer.pull(0)?.seq, 0);
  assert.equal(buffer.pull(0), null); // waiting for seq 1
  assert.equal(buffer.pull(150)?.seq, 5); // gap timeout -> resync
  assert.equal(buffer.stats().gaps, 4);
});

test('jitter buffer counts an underrun after playback started', () => {
  const buffer = new JitterBuffer({ targetMs: 20 });
  buffer.push({ seq: 0, pcm: new Int16Array(1) }, 0);
  assert.equal(buffer.pull(0)?.seq, 0);
  assert.equal(buffer.pull(0), null);
  assert.equal(buffer.stats().underruns, 1);
});

test('jitter buffer flush drops the cancelled utterance', () => {
  const buffer = new JitterBuffer({ targetMs: 20 });
  buffer.push({ seq: 0, pcm: new Int16Array(1) }, 0);
  buffer.push({ seq: 1, pcm: new Int16Array(1) }, 0);
  buffer.flush();
  // late frames from the cancelled utterance are rejected
  assert.equal(buffer.push({ seq: 1, pcm: new Int16Array(1) }, 0), false);
  // the next utterance's frames are accepted and play in order
  assert.equal(buffer.push({ seq: 2, pcm: new Int16Array(1) }, 0), true);
  assert.equal(buffer.pull(0)?.seq, 2);
});
