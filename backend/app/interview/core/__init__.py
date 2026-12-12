"""Interviewer core: provider-agnostic intelligence shared by Flask and the agent runtime.

This package is intentionally pure (stdlib only, no Flask/Mongo imports) so the
same prompts, arc, scoring contract and turn schema can run inside the legacy
Flask route and inside the realtime agent runtime.

Layout:
    persona.py  - canonical interviewer identity
    rules.py    - interviewer behaviour rules + system prompt
    arc.py      - six-phase interview arc and difficulty calibration
    scoring.py  - shared scoring contract / recommendation thresholds
    params.py   - JD-driven interview parameter generator
    schemas.py  - turn data model, parsing and spoken-line/probe guards
"""
