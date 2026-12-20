# Field-Name Normalization Plan

> Why: MongoDB does not enforce a schema, so the codebase drifted into two
> spellings per concept (`userId`/`user_id`, `createdAt`/`created_at`, ...).
> Every `$or` identity query and every casing branch is a maintenance and
> performance liability. This plan converges on ONE convention without a
> big-bang rewrite.

## 1. Canonical convention

| Layer | Convention | Example |
|---|---|---|
| **MongoDB documents (storage)** | `snake_case` | `user_id`, `created_at`, `session_id` |
| **API JSON responses (frontend contract)** | `camelCase` | `userId`, `createdAt`, `sessionId` |
| **Qdrant payloads** | `snake_case` | `candidate_id`, `org_id` |

Rationale: Python code, index declarations and most existing documents are
already snake_case; the two Next.js apps consume camelCase JSON. The mapping
belongs at the route boundary, not in the database.

## 2. Current drift inventory (backend source)

| Concept | snake_case | camelCase |
|---|---|---|
| created_at | 204 | createdAt: 58 |
| org_id | 195 | orgId: 71 |
| session_id | 162 | sessionId: 89 |
| candidate_id | 127 | candidateId: 40 |
| candidate_email | 99 | candidateEmail: 30 |
| user_id | 65 | userId: 84 |
| recruiter_id | 43 | recruiterId: 5 |

Plus **76** inline identity queries shaped
`{"$or": [{"id": X}, {"_id": X}, {"session_id": X}]}`.

> Counts include API response keys, not only stored fields - run the per-collection
> dry-run below before migrating to see actual document counts.

## 3. Migration tool

`backend/scripts/normalize_field_names.py` - one collection, explicit mapping:

```bash
cd backend
# 1. plan (read-only)
python scripts/normalize_field_names.py --collection users --mapping userId=user_id

# 2. apply (backs up affected docs first)
python scripts/normalize_field_names.py --collection users --mapping userId=user_id --apply
```

Guarantees: dry-run by default; never overwrites (documents with BOTH keys are
reported as conflicts and skipped); `--apply` copies every affected document
to `<collection>__pre_normalize_<UTC timestamp>` before renaming; idempotent.

## 4. Order of work (low risk -> high risk)

**Phase 1 - low-traffic collections (safe to start):**
`candidate_data_deletion_requests`, `admin_approval_requests`, `billing_invoices`,
`platform_llm_pricing`, `platform_infra_costs`, `ai_provider_models`

**Phase 2 - mid-traffic:**
`aptitude_*`, `practice_sessions`, `candidate_resumes`, `wallet_transactions`,
`email_otps`

**Phase 3 - hot collections (needs dual-read):**
`interview_sessions`, `users`, `wallets`, `billing_orders`, `organizations`,
`interview_invitations`, `candidate_notifications`

Per collection:
1. Dry-run and review counts/conflicts.
2. Add dual-read in code (`{"$or": [{old: v}, {new: v}]}`) and always write the
   canonical key - deploy.
3. Run `--apply` with backup.
4. Remove the legacy branch from code - deploy.
5. Re-run the dry-run: must report 0 affected docs.
6. Run the full test suite (`pytest tests`).

## 5. Identity consolidation

- **Session:** canonical `session_id`; keep `id` populated on write for
  backwards compatibility. Replace the 76 inline `$or` queries with one helper
  (e.g. `core.db.session_query(session_id)`) so the shape changes in one place.
- **User:** canonical `id` (string UUID) - already in `users.id`; `_id` stays
  Mongo's ObjectId and is only used internally.

## 6. Schema validators (after each collection is normalized)

```js
db.runCommand({
  collMod: "users",
  validator: { $jsonSchema: {
    bsonType: "object",
    required: ["id", "email"],
    properties: {
      id: { bsonType: "string" },
      email: { bsonType: "string" },
      created_at: { bsonType: ["date", "string"] }
    }
  }},
  validationLevel: "moderate",   // existing docs are not rewritten, new writes enforced
  validationAction: "warn"       // start with warn, flip to "error" after a clean week
})
```

## 7. Rollback

Backup collections are kept per run: restore documents from
`<collection>__pre_normalize_<timestamp>` (by `_id`) and revert the code deploy.
Drop backups only after a clean week.
