"""Interview domain package.

Canonical home for everything the AI interviewer needs on the Flask side:

    routes.py        - the interviewer HTTP surface (session lifecycle, turns,
                       TTS/STT, proctoring, recording, report, sandbox)
    agent_routes.py  - internal API used by the realtime agent runtime
    policy.py        - turn policy (assess, candidate Q&A, fallbacks)
    worker.py        - async scorecard job worker
    core/            - provider-agnostic interviewer intelligence
                       (persona, rules, arc, scoring, params, schemas)
"""
