"""Realtime interviewer agent runtime.

A separate ASGI service from the Flask system of record:

* ``agent_runtime.main``      - FastAPI app + ``/ws/interview/{id}``
* ``agent_runtime.protocol``  - wire protocol (JSON control + binary PCM16)
* ``agent_runtime.auth``      - short-lived, single-use audio tokens
* ``agent_runtime.session``   - per-session agent object and sequence window
* ``agent_runtime.event_log`` - append-only event log, checkpoints, resume
* ``agent_runtime.registry``  - one active agent per session

The package is pure-Python at import time: no Mongo, no provider keys.
``main`` wires the optional Mongo-backed stores at startup.
"""
