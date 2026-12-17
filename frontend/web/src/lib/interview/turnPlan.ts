/** Planned-turn helpers shared by the interview room and the agent context. */

export function isLastTurn(turnIndex: number | null | undefined, totalTurns: number | null | undefined): boolean {
  const turn = Number(turnIndex);
  const total = Number(totalTurns);
  if (!Number.isFinite(turn) || !Number.isFinite(total) || total <= 0) return false;
  return turn >= total;
}
