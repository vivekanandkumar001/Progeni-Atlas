# 24x7 Operations Runbook - Progeni Atlas

**Scope:** Always-on stack for the web API, the realtime interviewer agent, and the scorecard worker. This runbook covers start/stop, health, rollback, cost guardrails and incident steps.

---

## 1. Topology

| Service | Process | Port | Health |
|---|---|---|---|
| `web` | gunicorn `wsgi:app` | 8406 | `GET /health` |
| `agent` | uvicorn `agent_runtime.main:app` | 8001 | `GET /healthz`, `GET /metrics` |
| `worker` | `python -m app.interview.worker` | - | process alive (restart policy) |
| MongoDB | external Atlas | - | connection from web/agent/worker |
| Redis | external Upstash/Valkey | - | rate limit / cache |

Compose file: `docker-compose.prod.yml` (one image, three services, `restart: unless-stopped`).

---

## 2. Start / stop / update

```bash
# first boot (on the production host)
docker compose -f docker-compose.prod.yml up -d --build

# status + logs
docker compose -f docker-compose.prod.yml ps
docker compose -f docker-compose.prod.yml logs -f --tail=200 agent

# deploy a new commit
git pull
docker compose -f docker-compose.prod.yml up -d --build

# stop everything (drain first)
docker compose -f docker-compose.prod.yml stop -t 60
```

**Survive host reboot:** `sudo systemctl enable --now docker` (the `restart: unless-stopped` policy then brings services back).

**Secrets:** `backend/.env` (never committed): `AGENT_AUDIO_TOKEN_SECRET`, `AGENT_SERVICE_TOKEN`, `JWT_SECRET`, provider keys, `MONGO_URI`.

---

## 3. Health checks

```bash
curl -fsS http://127.0.0.1:8406/health
curl -fsS http://127.0.0.1:8001/healthz
curl -fsS http://127.0.0.1:8001/metrics | grep -E 'agent_(voice_to_voice|cost|stt_provider|tts_provider)'
```

Docker healthchecks run the same endpoints; `docker compose ps` shows `healthy`/`unhealthy`.

---

## 4. Deploy / rollback

- **Rollback:** `git checkout <last-good-sha> && docker compose -f docker-compose.prod.yml up -d --build`
- **Feature kill switches (env, no redeploy of code):**
  - `AGENT_VOICE_LOOP=false` - agent room falls back to legacy room
  - `AGENT_PRACTICE_ROLLOUT_PERCENT=0` / `AGENT_REAL_ROLLOUT_PERCENT=0`
  - `AGENT_MODEL_POLICY=static` - disable routing A/B
  - `AGENT_REPLAN_ENABLED=false`
  - `AGENT_S2S_ENABLED=false`
  - `AGENT_ASYNC_SCORECARD=false` - inline scorecard fallback
- After env change: `docker compose -f docker-compose.prod.yml up -d` (recreates changed services).

---

## 5. Scaling

- **Agent:** scale by concurrent WebSocket sessions, not CPU. Sessions are leased per pod (`interview_agent_sessions.lease_owner`), so multiple pods are safe. Add a replica behind a WS-capable load balancer (sticky not required thanks to the lease + resume token).
- **Web:** gunicorn workers 2 x 8 threads is the current baseline; increase with load.
- **Worker:** single instance is enough (atomic claim); add replicas for backlog.
- **Mongo:** Flex/M10 until p95 says otherwise; M30 for heavy production traffic.
- **Load test:** `backend/scripts/agent_load_test.py --sessions 100 --frames 30` (verified: 0 errors, p95 RTT ~23 ms locally). Scale to 500 on the production host.

---

## 6. Cost guardrails and the ₹3.5-5 target

Per-session guardrail: `AGENT_SESSION_BUDGET_INR=5` (default). Past the budget: no model escalation, no second pass, the interview continues.

Check the math:

```bash
backend/venv/Scripts/python.exe backend/scripts/unit_economics.py \
  --fixed-inr 4500 --variable-inr 2.0 --price-inr 5.0 --target-max 5 --sessions 2000
```

| Sessions/month | All-in per 10-min | Within ₹3.5-5? |
|---|---|---|
| 500 | ₹11.00 | No |
| 1,000 | ₹6.50 | No |
| 2,000 | ₹4.25 | **Yes** |
| 5,000 | ₹2.90 | Yes (below) |
| 10,000 | ₹2.45 | Yes (below) |

**Honest read:** ₹3.5-5 is reachable around **2,000 sessions/month on lean infra (₹4,500 fixed) with ₹2 variable cost** (Edge TTS primary, Groq batch STT, Flash-Lite routine model). At 1,000 sessions it is not reachable without cutting fixed cost or raising price. "World best quality" and the cheapest model tier are in tension: quality is protected by the eval gate and escalation on hard turns, not by claiming the cheapest path is best.

---

## 7. Alerts

| Signal | Threshold | Action |
|---|---|---|
| Agent WS down | 2 min | restart agent; check `/healthz` |
| Voice-to-voice p95 | > 2,500 ms (1h) | check STT/TTS fallback metrics, model routing |
| STT provider switch rate | > 5% (15m) | Deepgram/Groq status, breaker |
| TTS fallback rate | > 10% (15m) | Edge-TTS availability |
| Resume failure | > 1% | event log / lease / token TTL |
| Budget exhausted sessions | > 20% (1h) | check routing/escalation, token growth |
| Scorecard dead jobs | > 0 | inspect `scorecard_jobs`, retry after fix |
| Mongo / Redis errors | any sustained | provider status page |

Prometheus text: `agent` `/metrics` (`agent_voice_to_voice_ms_*`, `agent_cost_inr_*`, `stt_provider_switches`, `tts_provider_failures`, `agent_resume`, `circuit_opened`).

---

## 8. Backup / restore

- **Mongo:** Atlas continuous backup; test restore quarterly.
- **Recordings:** local `backend/recordings` volume - back up or move to object storage (still a P3 gap).
- **Secrets:** keep an encrypted offline copy; rotate quarterly.

---

## 9. Data retention

Super-admin governance page -> retention run (dry-run default). Now includes the agent event log and resume checkpoints (30 days). Cron (host):

```bash
# daily 03:00 IST - dry run first, then enforce after review
0 3 * * * docker exec progeni-web python -m ...
```

(The retention entrypoint is the super-admin API; use a service token script or extend `core/retention.py` with a CLI before scheduling.)

---

## 10. Incident checklist

1. Confirm impact: `/health`, `/healthz`, error logs, p95.
2. Stop the bleeding: kill switch or rollback.
3. Preserve evidence: logs, metrics snapshot, session ids.
4. Fix forward or roll back.
5. Postmortem with owner and date; update alert/runbook.

---

## 11. Known gaps (not automated yet)

- No managed object storage for recordings (local disk volume).
- No hosted Grafana/OTel collector; metrics are Prometheus text + CLI report.
- No automatic alerting daemon (alert rules documented only).
- Worker has no health endpoint (restart policy supervises it).
- Real-provider eval and A/B staging run need API keys.
