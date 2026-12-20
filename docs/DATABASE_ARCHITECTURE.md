# Progeni Atlas — Database & Schema Architecture

> Source of truth: `backend/core/db.py` (index set + schema version), route code for
> collection usage. Regenerate the checks with:
> `backend/scripts/connectivity_audit.py`, `backend/scripts/prune_legacy_collections.py`.

## 1. Storage responsibilities (polyglot persistence)

| Store | Owns | Why |
|---|---|---|
| **MongoDB Atlas** (`progeni_atlas`) | System of record: users/orgs, interview sessions, agent events, aptitude, resumes, wallet/billing, notifications, audit log, settings | Flexible documents + embedded transcripts, Atlas transactions for money moves |
| **Qdrant Cloud** (`candidate_resumes`) | ANN index of resume embeddings (tenant-scoped by `org_id`) | O(log N) vector search; MongoDB stays the durable source of truth |
| **Redis** (`RATE_LIMIT_STORAGE_URI`, `REDIS_URL`) | Rate-limit counters, LiveKit coordination | TTL + atomic INCR, no Mongo load on the auth hot path |
| **Local disk** (`UPLOAD_DIR`, `RECORDING_DIR`) | Resume files, interview recordings | Large blobs; purge by retention policy |
| **LiveKit / coturn** | Realtime WebRTC SFU + TURN relay | Not a database; media plane |

## 2. System data flow

```mermaid
flowchart LR
    subgraph clients [Frontends]
        U["users/ (Next.js)"]
        A["admin/ (Next.js)"]
    end

    U -->|"/api/* proxy route"| F
    A -->|"/api/* proxy route"| F

    subgraph backend [backend/]
        F["Flask API (wsgi:app)"]
        R["agent_runtime (FastAPI WS voice loop)"]
        W["worker (scorecards, aptitude scheduler)"]
    end

    F --> M[("MongoDB Atlas<br/>system of record")]
    R --> M
    W --> M

    F --> Q[("Qdrant Cloud<br/>resume ANN index")]
    F --> RS[("Redis<br/>rate limits / LiveKit")]
    F --> FS[("Local disk<br/>uploads / recordings")]
    F -.-> LK["LiveKit WebRTC"]
    F -.-> LLM["LLM / embedding providers"]
```

## 3. MongoDB collection domains

```mermaid
flowchart TB
    subgraph identity [Identity & Access]
        users
        refresh_tokens
        revoked_tokens
        email_otps
        organizations
        organization_invites
        organization_quota_overrides
        role_permissions
        user_permission_overrides
        impersonation_codes
        admin_approval_requests
        platform_leases
    end

    subgraph interviews [Interviews & Agent Runtime]
        interview_sessions
        interview_invitations
        interview_agent_events
        interview_agent_sessions
        proctoring_events
        lobby_checks
        hardware_diagnostics
    end

    subgraph aptitude [Aptitude Engine]
        aptitude_sessions
        aptitude_attempts
        aptitude_events
        aptitude_generated_bank
        aptitude_item_status
        aptitude_question_usage
    end

    subgraph resumes [Resumes & Vectors]
        candidate_resumes
        resume_vectors
    end

    subgraph hiring [Recruiter / ATS / Jobs]
        job_profiles
        jobs
        job_postings
        recruiter_jobs
        evaluation_rubrics
        ats_integrations
        ats_sync_logs
        dossier_webhooks
        webhook_dispatch_logs
        company_careers
        career_applications
        candidates
    end

    subgraph money [Wallet & Billing]
        wallets
        wallet_transactions
        billing_accounts
        billing_orders
        billing_invoices
        billing_ledger
        billing_rate_cards
        packages
    end

    subgraph notify [Notifications & Email]
        candidate_notifications
        recruiter_notifications
        notifications
        email_dispatch_logs
    end

    subgraph platform [Platform / Metering / Audit]
        platform_settings
        platform_llm_pricing
        platform_infra_costs
        platform_shadow_usage_events
        platform_llm_eval_runs
        platform_anomaly_counters
        platform_security_alerts
        audit_logs
        counters
        _meta
    end

    subgraph misc [Candidate Misc]
        practice_sessions
        candidate_drills
        candidate_nps
        candidate_data_deletion_requests
    end
```

## 4. Key data flows

### Interview turn (realtime)
```mermaid
sequenceDiagram
    participant C as Candidate browser
    participant R as agent_runtime (WS)
    participant M as MongoDB
    participant F as Flask API
    C->>R: audio / answer
    R->>M: interview_agent_events (append, seq)
    R->>M: interview_agent_sessions (checkpoint)
    R->>F: internal API (turn commit)
    F->>M: interview_sessions (history, scorecard)
    F-->>C: next question
```

### Resume semantic search
```mermaid
flowchart LR
    up[Resume upload] --> emb[Embedding provider]
    emb --> mv[("MongoDB resume_vectors<br/>(source of truth)")]
    emb --> qv[("Qdrant candidate_resumes<br/>(ANN copy, org-scoped)")]
    q[Recruiter query] --> qemb[Embed query]
    qemb --> qv
    qv -->|hits| res[Ranked candidates]
    qv -.->|Qdrant unavailable| mv
    mv -.->|brute-force cosine| res
```

### Money movement (wallet settlement)
```mermaid
flowchart LR
    done[Interview finishes] --> tx{"Atlas transaction"}
    tx --> w[("wallets: $inc balance")]
    tx --> l[("wallet_transactions: ledger row")]
    tx -->|commit| ok[Settled]
    tx -->|abort| none[Both rolled back]
```

## 5. Operational notes

- **Schema versioning:** `_SCHEMA_VERSION` in `backend/core/db.py`, stored in `_meta.schema_version`. Index set applies on boot when stale (or via `scripts/migrate_db.py`).
- **TTL collections:** `email_otps.expires_at`, `rate_limits.created_at`, `revoked_tokens.expires_at`, `refresh_tokens.expires_at`, `platform_anomaly_counters.windowEnd`, `agent_audio_token_jti.expires_at`.
- **Audit trail:** `audit_logs` is hash-chained (SHA-256, `seq` + `prev_hash`) for tamper evidence (`backend/core/audit_chain.py`).
- **Known follow-ups:**
  - 14 code-referenced collections are not yet created in the live DB (Mongo creates them on first write).
  - 31 legacy collections in the live DB are no longer referenced by code; review then prune with `scripts/prune_legacy_collections.py` (dry-run by default).
  - Field-name drift remains (`userId`/`user_id`, `sessionId`/`session_id`, `createdAt`/`created_at`) because MongoDB does not enforce schemas; a normalization pass + `$jsonSchema` validators is the recommended next step.
  - Financial correctness would be stronger on PostgreSQL (double-entry ledger, NUMERIC money); MongoDB Atlas transactions are the current best available option.
