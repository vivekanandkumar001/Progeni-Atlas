/**
 * Candidate microphone sequence alignment across refreshes/reconnects.
 *
 * The server keeps a per-session seq window; a refreshed client must continue
 * where the server expects instead of restarting at 0 (which the server would
 * reject as duplicates forever). The server's `hello_ack.next_expected` is
 * authoritative; sessionStorage is only a pre-handshake hint.
 */
export function alignMicSeq(input: {
  serverNextExpected?: number | null;
  storedSeq?: number | null;
  currentSeq?: number | null;
}): number {
  const server = input.serverNextExpected;
  if (typeof server === 'number' && Number.isFinite(server) && server >= 0) {
    return Math.floor(server);
  }
  const stored =
    typeof input.storedSeq === 'number' && Number.isFinite(input.storedSeq) ? input.storedSeq : 0;
  const current =
    typeof input.currentSeq === 'number' && Number.isFinite(input.currentSeq) ? input.currentSeq : 0;
  return Math.max(0, Math.floor(Math.max(stored, current)));
}
