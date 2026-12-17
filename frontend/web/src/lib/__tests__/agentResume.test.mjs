import assert from 'node:assert/strict';
import test from 'node:test';

import { pickResumeAck } from '../interview/agentResume.ts';

test('the playback ack is the resume ack', () => {
  assert.equal(pickResumeAck({ playbackAck: 12, inboundAck: 900 }), 12);
  assert.equal(pickResumeAck({ playbackAck: 0, inboundAck: 900 }), 0);
});

test('the inbound ack is never used for resume', () => {
  assert.equal(pickResumeAck({ inboundAck: 900 }), 0);
  assert.equal(pickResumeAck({ playbackAck: null, inboundAck: 900 }), 0);
  assert.equal(pickResumeAck({ playbackAck: Number.NaN, inboundAck: 900 }), 0);
  assert.equal(pickResumeAck({ playbackAck: -1, inboundAck: 900 }), 0);
});
