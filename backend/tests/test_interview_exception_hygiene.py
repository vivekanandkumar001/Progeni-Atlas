"""Guard: no silent broad `except Exception: pass` in app/interview.

Broad handlers that return a documented fallback or log are allowed; a bare
swallow with no log hides provider/DB failures. The reviewed baseline was 23
silent handlers, all converted to contextual logging.
"""
import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "app" / "interview"


def _silent_broad_handlers() -> list[str]:
    found: list[str] = []
    for path in sorted(ROOT.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.ExceptHandler):
                continue
            if isinstance(node.type, ast.Name):
                name = node.type.id
            elif isinstance(node.type, ast.Attribute):
                name = node.type.attr
            else:
                name = "bare"
            if name not in ("Exception", "BaseException", "bare"):
                continue
            if len(node.body) == 1 and isinstance(node.body[0], ast.Pass):
                found.append(f"{path.name}:{node.lineno}")
    return found


def test_no_silent_broad_except_in_interview_package():
    assert _silent_broad_handlers() == []
