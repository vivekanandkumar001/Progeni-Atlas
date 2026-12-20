"""Time-based plan extension is bounded and deterministic."""

from datetime import datetime, timedelta, timezone

from app.interview.adaptive_plan import (
    choose_focus,
    extension_question,
    extra_question_count,
    looks_like_question,
    remaining_seconds,
    should_extend,
)


def test_remaining_seconds_counts_from_started_at():
    now = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
    started = (now - timedelta(minutes=3)).isoformat()
    assert remaining_seconds({'started_at': started, 'duration_minutes': 10}, now=now) == 420


def test_remaining_seconds_unknown_without_start():
    assert remaining_seconds({}) is None
    assert remaining_seconds(None) is None


def test_should_extend_only_when_time_and_budget_remain(monkeypatch):
    monkeypatch.setenv('INTERVIEW_MIN_REMAINING_SECONDS', '90')
    monkeypatch.setenv('INTERVIEW_MAX_EXTRA_QUESTIONS', '2')
    monkeypatch.setenv('INTERVIEW_WRAPUP_RESERVE_SECONDS', '0')
    assert should_extend(remaining=120, extra_count=0, has_question_text=True) is True
    assert should_extend(remaining=60, extra_count=0, has_question_text=True) is False
    assert should_extend(remaining=120, extra_count=2, has_question_text=True) is False
    assert should_extend(remaining=120, extra_count=0, has_question_text=False) is False
    assert should_extend(remaining=None, extra_count=0, has_question_text=True) is False


def test_should_extend_reserves_time_for_wrap_up(monkeypatch):
    monkeypatch.setenv('INTERVIEW_MIN_REMAINING_SECONDS', '90')
    monkeypatch.setenv('INTERVIEW_WRAPUP_RESERVE_SECONDS', '90')
    monkeypatch.setenv('INTERVIEW_MAX_EXTRA_QUESTIONS', '4')
    assert should_extend(remaining=179, extra_count=0, has_question_text=True) is False
    assert should_extend(remaining=180, extra_count=0, has_question_text=True) is True


def test_choose_focus_picks_least_covered_scored_phase():
    questions = [
        {'phase': 'warm_open', 'stage': 'Warm Open'},
        {'phase': 'technical_core', 'stage': 'Technical Core'},
        {'phase': 'behavioral', 'stage': 'How You Work'},
        {'phase': 'technical_core', 'stage': 'Technical Core'},
        {'phase': 'close', 'stage': 'Wrap Up'},
    ]
    # After two technical questions were asked, behavioral is least covered.
    assert choose_focus(questions, current_turn=4) == ('behavioral', 'How You Work')
    assert choose_focus(questions, current_turn=5)[0] == 'behavioral'
    assert choose_focus([], current_turn=1) == ('technical_core', 'Technical Core')


def test_extension_question_is_scored_and_marked():
    q = extension_question(
        session_id='s1',
        index=1,
        text='  Why did you choose that?  ',
        phase='behavioral',
        stage='How You Work',
        target_competency='How You Work',
        source='synthesized',
    )
    assert q['id'] == 's1-x1'
    assert q['prompt_text'] == 'Why did you choose that?'
    assert q['phase'] == 'behavioral'  # never 'probe' (unscored)
    assert q['adaptive_extension'] is True
    assert q['target_competency'] == 'How You Work'
    assert extra_question_count([q, {'id': 'core'}]) == 1


def test_looks_like_question():
    assert looks_like_question('What would you change about that design?') is True
    assert looks_like_question('Thanks, that is all.') is False
