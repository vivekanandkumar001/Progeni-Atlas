# Production Deployment - Progeni Atlas

This is the executable deployment guide for the 24x7 stack. It is written so an operator with the credentials can finish the items that cannot be done from a development session.

**What is already in the repo**

- `docker-compose.prod.yml` - web (8406), agent WS (8001), scorecard worker
- `deploy/nginx/progeni.conf` - TLS, security headers, body limits, rate limits, WS proxy
- `deploy/systemd/progeni-stack.service` - boot-time supervision
- `backend/scripts/fetch_silero_vad.py` - pinned VAD model
- `backend/scripts/agent_load_test.py`, `agent_soak.py` - load + 72h soak
- `backend/scripts/agent_latency_report.py` - p50/p95 + SLO
- `docs/observability/agent-alerts.yml`, `agent-grafana-dashboard.json`
- `.github/workflows/backend-ci.yml` - tests + quality gate

---

## 1. Accounts and credentials required

| Service | Purpose | What to create |
|---|---|---|
| Ubuntu host (Mumbai region) | Runs the compose stack | 4 vCPU / 8 GB minimum |
| MongoDB Atlas | Database | M10+ in `ap-south-1` (Mumbai) |
| Redis (Upstash/Valkey) | Rate limit/cache | Mumbai region |
| Domain + DNS | progeni.live | A record to the host |
| Let's Encrypt | TLS | certbot on the host |
| Gemini API | LLM + TTS | API key |
| Groq | Batch STT | API key |
| Deepgram | Streaming STT (optional) | API key |
| S3/R2/MinIO | Recordings | Bucket + credentials |
| Razorpay | Billing | Merchant account + plans |
| IdP (Google/Okta/Entra) | SSO | OIDC app registration |
| Cloudflare/AWS WAF | Managed WAF | Zone/account rules |
| LiveKit (optional) | Media SFU | Cloud project or self-host |

Secrets go in `backend/.env` on the host, never in git.

---

## 2. Host setup

```bash
# Ubuntu 24.04, Mumbai region
sudo apt update && sudo apt install -y docker.io docker-compose-v2 nginx certbot python3-certbot-nginx ffmpeg
sudo systemctl enable --now docker nginx

sudo mkdir -p /opt/progeni && sudo chown "$USER" /opt/progeni
git clone <repo> /opt/progeni
cd /opt/progeni

# VAD model (gitignored, pinned SHA-256)
backend/venv/Scripts/python.exe backend/scripts/fetch_silero_vad.py   # dev machine
# on the host: python3 backend/scripts/fetch_silero_vad.py
```

Copy `backend/.env` (from your secret manager) with at least:

```env
APP_ENV=production
MONGO_URI=...
REDIS_URL=...
JWT_SECRET=...
AGENT_AUDIO_TOKEN_SECRET=...
AGENT_SERVICE_TOKEN=...
AGENT_ALLOWED_ORIGINS=https://progeni.live
GEMINI_API_KEY=...
GROQ_API_KEY=...
DEEPGRAM_API_KEY=...
RECORDINGS_S3_BUCKET=...
AWS_REGION=ap-south-1
AGENT_VOICE_LOOP=true
AGENT_VAD_ENGINE=silero
AGENT_PRACTICE_ROLLOUT_PERCENT=10
AGENT_REAL_ROLLOUT_PERCENT=0
AGENT_ASYNC_SCORECARD=true
AGENT_SESSION_BUDGET_INR=5
AGENT_MODEL_POLICY=static
AGENT_REPLAN_ENABLED=false
AGENT_S2S_ENABLED=false
```

---

## 3. Bring the stack up

```bash
cd /opt/progeni
docker compose -f docker-compose.prod.yml up -d --build
docker compose -f docker-compose.prod.yml ps

curl -fsS http://127.0.0.1:8406/health
curl -fsS http://127.0.0.1:8001/healthz
```

Enable at boot:

```bash
sudo cp deploy/systemd/progeni-stack.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now progeni-stack
```

TLS + edge:

```bash
sudo cp deploy/nginx/progeni.conf /etc/nginx/sites-available/progeni.conf
sudo ln -sf /etc/nginx/sites-available/progeni.conf /etc/nginx/sites-enabled/
sudo certbot --nginx -d progeni.live -d www.progeni.live
sudo nginx -t && sudo systemctl reload nginx
```

Frontend: Vercel project, region `bom1` (Mumbai), `NEXT_PUBLIC_API_BASE=https://progeni.live`.

---

## 4. Verify before opening traffic

```bash
# 500-concurrency smoke (verified locally: 0 errors, p95 ~145 ms)
backend/venv/Scripts/python.exe backend/scripts/agent_load_test.py --url ws://127.0.0.1:8012 --sessions 500 --frames 30

# Latency SLO from real turns
backend/venv/Scripts/python.exe backend/scripts/agent_latency_report.py --since 1d
```

Notes:
- The load test defaults to port 8012; the agent service listens on 8001. Pass `--url ws://127.0.0.1:8001` or run a second dev instance on 8012.
- `AGENT_ALLOW_INSECURE=true` is for local/load tests only. Production must use the signed audio token.

---

## 5. 72-hour soak

With the agent up and a staging session allowed:

```bash
nohup backend/venv/Scripts/python.exe backend/scripts/agent_soak.py \
  --url ws://127.0.0.1:8012 --hours 72 --sessions 50 --interval 60 \
  > reports/soak.log 2>&1 &
```

The runner writes one JSON line per round to `reports/agent_soak.jsonl`, stops after 3 consecutive failed rounds, and writes `reports/agent_soak_summary.json`.

**This cannot be shortened honestly** - 72 hours is wall-clock. A 10-second smoke run only proves the harness works.

---

## 6. Rollout

```env
# step 1 (staging): practice only
AGENT_PRACTICE_ROLLOUT_PERCENT=10
AGENT_REAL_ROLLOUT_PERCENT=0

# step 2 after the 72h soak + p95/SLO review
AGENT_PRACTICE_ROLLOUT_PERCENT=50

# step 3 only after 2 weeks of clean data
AGENT_PRACTICE_ROLLOUT_PERCENT=100
AGENT_REAL_ROLLOUT_PERCENT=10
```

Rollback: flip the env and recreate the agent:

```bash
docker compose -f docker-compose.prod.yml up -d
# or full rollback
git checkout <last-good-sha> && docker compose -f docker-compose.prod.yml up -d --build
```

---

## 7. Region

- MongoDB Atlas: `ap-south-1` (Mumbai)
- Host VM: Mumbai
- Vercel: `bom1`
- S3/R2: closest available region; latency only affects recording upload

---

## 8. SSO (external setup required)

The repo does not ship an OIDC login flow. To enable SSO:

1. Create an OIDC app with the IdP (redirect `https://progeni.live/auth/callback`).
2. Provide `SSO_ISSUER`, `SSO_CLIENT_ID`, `SSO_CLIENT_SECRET` in `backend/.env`.
3. Implement/verify the callback route against the IdP's discovery document before enabling for an org.

Until then, email/password login stays the only path.

---

## 9. Billing (external setup required)

Razorpay charges **2% + 18% GST** on successful domestic payments. Plan creation, invoices and subscriptions live in the Razorpay dashboard; the app currently has wallet/pack logic, not agent-plan subscriptions. Configure plans in the dashboard and reconcile with `backend/scripts/unit_economics.py`.

---

## 10. Premium speech-to-speech (external setup required)

Code: `agent_runtime/s2s.py` (`GeminiLiveCodec`, `OpenAIRealtimeCodec`, `RealtimeS2SSession`).

To go live you still need provider credentials and a verified wire protocol:

```env
AGENT_S2S_ENABLED=false        # keep off until validated
AGENT_S2S_USD_PER_MINUTE=...   # verify on the provider pricing page
AGENT_S2S_MAX_MINUTES=15
AGENT_S2S_MAX_ORG_MINUTES=1000
```

The codecs are fixture-tested, not live-tested. Run one real session with the provider before flipping the enterprise flag.

---

## 11. Managed WAF (external setup required)

`deploy/nginx/progeni.conf` provides rate limits, security headers and body limits. For a real WAF:

1. Put the domain behind Cloudflare or AWS WAF.
2. Enable OWASP CRS, bot management and a rate-limit rule for `/api/*` and `/ws/interview/*`.
3. Keep the origin restricted to the WAF's IP ranges.
4. Test with `curl -I https://progeni.live` and a staging attack payload set.

---

## 12. What is still manual

- Actual host provisioning and DNS
- IdP, Razorpay, S3, WAF, LiveKit account configuration
- Real-provider validation (Gemini, Deepgram, S2S)
- 72h soak (wall-clock)
- Regional failover (a second region is an architecture change, not a config flag)
