/**
 * QUESTION_STALE recovery for the agent room.
 *
 * The agent resolves the active question server-side and rejects a stale
 * question id with `QUESTION_STALE`. On that error the room refetches the
 * interview contract and re-sends `start_turn` with the new id. Retries are
 * capped so a permanently stale server can never loop the client forever.
 *
 * Repro (documented): open the agent room, let turn N start, then advance the
 * session from another tab (or call the commit API) so the server's active
 * question id changes; the next `start_turn` gets QUESTION_STALE and the room
 * must refetch and retry exactly once per new contract, at most twice.
 */
export const MAX_STALE_TURN_RETRIES = 2;

export function shouldRetryStaleTurn(
  code: string | null | undefined,
  attempts: number,
): boolean {
  return code === 'QUESTION_STALE' && attempts < MAX_STALE_TURN_RETRIES;
}
