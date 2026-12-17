/**
 * Resume ack selection for the agent audio socket.
 *
 * The inbound `ack` is the server's seq-window position for candidate mic
 * frames; the `playback_ack` is the last interviewer audio frame the browser
 * actually played. They are different sequence spaces. Resume replay must use
 * the playback ack, never the inbound one.
 */
export function pickResumeAck(input: {
  playbackAck?: number | null;
  inboundAck?: number | null;
}): number {
  const playback = input.playbackAck;
  if (typeof playback === 'number' && Number.isFinite(playback) && playback >= 0) {
    return Math.floor(playback);
  }
  // No playback evidence: replay from the start rather than trusting the
  // inbound ack (which would skip unplayed interviewer audio).
  return 0;
}
