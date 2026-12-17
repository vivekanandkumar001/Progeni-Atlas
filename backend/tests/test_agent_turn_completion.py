"""B6: the last planned turn finishes the interview instead of repeating Q6."""
from app.interview.agent_routes import _resolve_next_turn


def test_middle_turn_advances():
    assert _resolve_next_turn(current_turn=2, total_turns=6, finished=False) == (3, False)


def test_sixth_turn_completes_and_stays_on_the_last_question():
    # next_turn would be 7 > 6 -> finished, turn stays 6 (no Q6 repeat).
    assert _resolve_next_turn(current_turn=6, total_turns=6, finished=False) == (6, True)


def test_explicit_finish_is_preserved():
    assert _resolve_next_turn(current_turn=4, total_turns=6, finished=True) == (4, True)


def test_probe_turn_does_not_skip_the_core_question():
    # Probe turns keep the same turn_index; the core question is still next.
    assert _resolve_next_turn(current_turn=3, total_turns=6, finished=False) == (4, False)
