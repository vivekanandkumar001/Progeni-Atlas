"""Architecture guard: the HTTP route module is a surface, not a library.

The realtime agent, workers, media routes and candidate routes must depend on
``app.interview.services`` / ``session_helpers`` - never on
``app.interview.routes``. Only the composition root and tests may import it.
"""
from pathlib import Path

import app.interview.routes as interview_routes
from app.interview.services import contract, questions, scorecard

BACKEND = Path(__file__).resolve().parents[1]

# Legitimate importers: the Flask app wiring and the tests that exercise routes.
ALLOWED = {
    Path("routes") / "__init__.py",
}


def test_routes_reexports_services_same_objects():
    assert interview_routes.build_interview_contract is contract.build_interview_contract
    assert interview_routes.get_session_questions_data is contract.get_session_questions_data
    assert (
        interview_routes.generate_dynamic_session_questions
        is questions.generate_dynamic_session_questions
    )
    assert (
        interview_routes.synthesize_conversational_next_question
        is questions.synthesize_conversational_next_question
    )
    assert interview_routes.generate_dynamic_scorecard is scorecard.generate_dynamic_scorecard


def test_no_production_module_imports_the_http_route_module():
    offenders = []
    for path in BACKEND.rglob("*.py"):
        parts = set(path.parts)
        if parts & {"venv", "__pycache__", "tests"}:
            continue
        relative = path.relative_to(BACKEND)
        if relative == Path("app") / "interview" / "routes.py" or relative in ALLOWED:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        if "from app.interview.routes import" in text or "import app.interview.routes" in text:
            offenders.append(str(relative))
    assert offenders == [], f"import from app.interview.services instead: {offenders}"


def test_services_layer_is_flask_free():
    """Services are domain logic: no Flask request/response objects allowed."""
    offenders = []
    for path in (BACKEND / "app" / "interview" / "services").glob("*.py"):
        text = path.read_text(encoding="utf-8", errors="replace")
        if "from flask" in text or "import flask" in text:
            offenders.append(path.name)
    assert offenders == [], f"services must stay Flask-free: {offenders}"
