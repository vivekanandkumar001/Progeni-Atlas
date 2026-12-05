# Industry Fields: Product Audit vs Industry Standards

**Date:** 2026-11-24  
**Scope:** Every use of `industry` / `industries` across `backend/` and `frontend/`, compared with the classification systems used by recruiting and talent platforms.  
**Outcome:** A canonical NAICS 2022 sector field now backs the recruiter organization profile, with a custom escape hatch and backward-compatible display string.

---

## 1. Executive summary

Before this change, "industry" in Progeni Atlas was a **required free-text string** on the recruiter organization profile (`industry: "Artificial Intelligence / SaaS"`). It had:

- no controlled vocabulary, code, or version;
- no validation on write;
- no aggregation, filtering, or benchmark grouping;
- no path into interview prompts, rubrics, or reports;
- a naming collision with `INDUSTRY_ROLE_BLUEPRINTS`, which are actually **job-family templates**, not industry taxonomy.

Industry peers do not treat this field as decoration. LinkedIn Recruiter migrated its taxonomy to align with **NAICS**, exposing a versioned hierarchy of 400+ industries with parent/child relationships. ATS platforms (Greenhouse, Lever, Workday) model structured fields as single-select/dropdown options with an admin-defined "Other" path, while free text is mostly reserved for imports.

The platform now stores:

| Field | Type | Meaning |
| --- | --- | --- |
| `industry` | string | Display label (legacy-compatible) |
| `industryCode` | string | `11`, `51`, `31-33`, … or `OTHER` |
| `industryTaxonomy` | string | `NAICS_2022` or `CUSTOM` |

---

## 2. Industry benchmarks considered

| System | Granularity | Structure | Why it matters to this product |
| --- | --- | --- | --- |
| **NAICS 2022** (U.S. Census Bureau / OMB) | 20 two-digit sectors; 96 subsectors; 308 groups; 689 industries; 1,012 six-digit national industries | Hierarchical, versioned, government-maintained | Best default for a global hiring product that wants comparable analytics. LinkedIn explicitly aligned its Recruiter/Talent Insights taxonomy to NAICS. |
| **ISIC Rev. 4** (UN) | 21 sections (A–U) | International counterpart to NAICS | Useful if the product expands beyond North America; can be crosswalked from NAICS later. |
| **GICS** (S&P / MSCI) | 11 sectors, 24 industry groups, 69 industries, 158 sub-industries | Designed for equity markets | Strong for financial benchmarking, too finance-centric for an HR platform's company profile. |
| **LinkedIn Industry Taxonomy** | 400+ industries | Versioned tree (`V1_0`, `V2_5`, `V2_6`, `V2_7`, `DEFAULT`) with `parentIndustries` / `childrenIndustries` and localized names | Closest peer pattern: controlled picker + version + hierarchy + API. We adopt its NAICS-aligned structure but keep the simpler 20-sector level for v1. |
| **ATS custom fields** (Greenhouse / Workday / Lever) | Org-defined single-select or multi-select | Options synced across job/candidate/offer objects | Confirms that a dropdown with a governed option list is the industry norm; arbitrary free text is an integration fallback, not the primary UX. |

**Decision:** adopt the **NAICS 2022 2-digit sector level** as the canonical vocabulary, persist the taxonomy version, and preserve free text only for explicitly custom values.

Sources:
- <https://www.census.gov/naics/> — official NAICS introduction and 2022 reference files
- <https://www.naics.com/business-lists/counts-by-naics-code/> — published list of 20 sectors
- <https://learn.microsoft.com/en-us/linkedin/shared/references/v2/standardized-data/industrytaxonomyversions> — LinkedIn versioned hierarchical industry API, 400+ NAICS-aligned industries
- <https://www.linkedin.com/help/recruiter/answer/a1425422> — LinkedIn Recruiter/Talent Insights industry filtering
- <https://support.greenhouse.io/hc/en-us/articles/360002158492-Custom-options-sync-for-Workday> — single/multi-select custom-field sync in an ATS

---

## 3. Inventory of existing `industry` usage

### 3.1 Backend

| Location | Before this change | Assessment |
| --- | --- | --- |
| `backend/routes/recruiter_routes.py:90` (pre-change) | `org_payload["industry"] = org_data.get("industry") or user.get("industry") or ""` | Free text passed straight through. No code/version. |
| `backend/routes/recruiter_routes.py:167,206` (pre-change) | `PUT /api/recruiter/profile` stored `org["industry"]` verbatim | No validation; any typo created a new "industry". |
| `backend/routes/recruiter_routes.py:1829` (pre-change; now `:1865`) | `INDUSTRY_ROLE_BLUEPRINTS` — 5 role templates (`fullstack`, `backend`, `frontend`, `devops`, `aiml`) with weights/skills | Misleading name: keyed by **job family**, not company industry. Kept as-is but documented; do not confuse with taxonomy. |
| `backend/routes/recruiter_routes.py:1884` (pre-change) | Rubrics endpoint docstring mentions "industry blueprints" | Same naming collision. |
| `backend/routes/candidate_routes.py:1339` | Prompt says "industry-calibrated job description" | No industry value is actually supplied to the LLM. |
| `backend/core/interview_params.py:90` | `Domain Context Knowledge` parameter reasons about "industry context" | No industry value is supplied; parameter is generic. |
| `backend/core/wallet.py:52` | "industry defaults" for welcome credits | Product-wide defaults, **not** customer industry. Correct usage of the word. |
| `backend/core/email.py`, `backend/core/retention.py`, `backend/core/db.py` | "industry standard" in comments/log messages | Marketing/documentation language, not a data field. |

### 3.2 Frontend

| Location | Before this change | Assessment |
| --- | --- | --- |
| `frontend/web/src/app/recruiter/profile/page.tsx:51` | `OrganizationData.industry: string` | Only shape; no code or taxonomy. |
| Same file, `:92` | Empty string default | Required free-text input, placeholder `"Artificial Intelligence / SaaS"`. |
| Same file, `:527-543` (pre-change) | `<input type="text" name="industry" required />` | Uncontrolled vocabulary; typo drift guaranteed. |
| Rubrics page | Consumes `industryBlueprints` from the rubrics API | Treats role blueprints as industry grouping — UI copy should be clarified in a follow-up. |

### 3.3 Gaps vs peers

| Gap | Severity | Peer practice |
| --- | --- | --- |
| Free text with no code | High | NAICS/LinkedIn use stable IDs + labels |
| No taxonomy version persisted | High | LinkedIn exposes explicit taxonomy versions |
| No validation on PUT | High | ATS single-select fields validate against options |
| Composite legacy values not normalized | Medium | Crosswalk/aliasing during migration |
| Industry never reaches interview prompts or reports | Medium | Domain calibration should be an explicit prompt input |
| `INDUSTRY_ROLE_BLUEPRINTS` name implies company-industry taxonomy | Low | Name should reflect job family |
| `blueprintId` was write-only: accepted by `POST /rubrics` but never returned by `GET /rubrics` | Medium | Round-trip stable option IDs |
| "Use Blueprint for New Role" dropped the weights and `recommendedInstructions` | Medium | Preserve the calibrated template end-to-end |
| Weight sums validated only in the browser | Medium | Validate all writes server-side |
| Four divergent blueprint sources (backend constant, 5-item UI fallback, 3-item UI fallback, hardcoded count) | Low | Single source of truth with one fallback |

---

## 4. Changes implemented

### New backend module — `backend/core/industry_taxonomy.py`

- `INDUSTRY_SECTORS`: all 20 NAICS 2022 sectors with codes, canonical labels, and recruiter-language aliases (`SaaS`, `fintech`, `healthcare`, `edtech`, `logistics`, …).
- `resolve_industry(value)`: accepts codes (`51`, `31-33`, `NAICS code 62`), canonical labels, aliases, and unanimous composite legacy values (`Artificial Intelligence / SaaS` → `Information`). Ambiguous composites (`Information Technology / Consulting`) are deliberately **not** guessed.
- `canonicalize_industry(value)`: returns `industry`, `industryCode`, `industryTaxonomy`, `industryMatched`. Unrecognized values are preserved verbatim and tagged `CUSTOM` / `OTHER`.
- `industry_options()` and `industry_display()` for API pickers and prompts/reports.

### Backend API — `backend/routes/recruiter_routes.py`

- New authenticated endpoint: `GET /api/recruiter/industries` → `{ success, taxonomy, industries }`.
- `GET /api/recruiter/profile` now returns `industryCode` and `industryTaxonomy` alongside the legacy `industry` string.
- `PUT /api/recruiter/profile` normalizes either a label or a code through `canonicalize_industry()` and persists `industry`, `industry_code`, `industry_taxonomy` to the organization document.

### Interview propagation

- Both recruiter scheduling paths now resolve the organization's canonical industry with `industry_display()` and prepend `Industry context: …` to `config.job_description`. Since `interview_routes.py` already feeds `config.job_description` to `interviewer_policy`, "industry-calibrated" is now literal for recruiter-created interviews.
- `config.industry` and `config.industry_code` are also stored on the session for reporting/analytics.

### Rubrics / role-family blueprints

- `GET /api/recruiter/rubrics` now returns `blueprintId` from the stored rubric or job profile (previously write-only).
- `POST /api/recruiter/rubrics` and `POST /api/recruiter/jobs` validate weights server-side (four standard dimensions, non-negative, sum 100) and validate `blueprintId` against the known role-family set.
- `POST /api/recruiter/jobs` persists `blueprint_id`, `weights`, and `custom_instructions`, so "Use Blueprint for New Role" no longer reverts to a generic 40/30/15/15 rubric.
- UI: blueprint id and calibration survive both edit and new-role flows; the tab count is derived from the blueprint list; both offline fallbacks now use one shared 5-item constant.
- Bug fix: `industryCode: "OTHER"` with no custom text no longer stores the literal string `"OTHER"`; an explicit empty submission clears the field cleanly.

### Frontend

- New `frontend/web/src/lib/industry-taxonomy.ts`: mirrored 20-sector fallback list, `OTHER_INDUSTRY_OPTION`, and `industryOptionForValue()`.
- `recruiter/profile/page.tsx`: industry is now a `<select>` populated from `/api/recruiter/industries` (local fallback when offline), with a conditional free-text input for "Other / custom industry". The form keeps `industry`, `industryCode`, and `industryTaxonomy` in sync on save.
- `recruiter/rubrics/page.tsx`: blueprint round-trip, shared fallback, dynamic count.

### Tests

- `backend/tests/test_industry_taxonomy.py` — 7 tests covering sector count/codes, code/label/alias resolution, composite normalization, ambiguity, empty/custom values, and API payload shape.
- `frontend/web/src/lib/__tests__/industry-taxonomy.test.mjs` — 2 tests for parity with the backend vocabulary and custom fallback.

Verification:
- `python -m pytest tests -q` → **127 passed** (includes 7 new taxonomy tests).
- `npm test` → **55 passed** (includes 2 new taxonomy tests).
- `npx tsc --noEmit` still reports pre-existing `lucide-react` export errors across the app; **none** originate from the taxonomy files or the modified pages' new code.

---

## 5. API contract

```jsonc
// GET /api/recruiter/industries
{
  "success": true,
  "taxonomy": "NAICS_2022",
  "industries": [
    { "code": "11", "label": "Agriculture, Forestry, Fishing and Hunting", "taxonomy": "NAICS_2022" },
    // ... 18 more sectors
    { "code": "92", "label": "Public Administration", "taxonomy": "NAICS_2022" }
  ]
}

// GET /api/recruiter/profile → organization
{
  "industry": "Information",
  "industryCode": "51",
  "industryTaxonomy": "NAICS_2022",
  "industryMatched": true
}

// Custom/unmapped value
{
  "industry": "Quantum bio-haptics",
  "industryCode": "OTHER",
  "industryTaxonomy": "CUSTOM",
  "industryMatched": false
}
```

---

## 6. Migration and backfill plan

1. Read all `users.industry` and `organizations.industry` strings.
2. Run `canonicalize_industry()` on each.
3. When `industryMatched` is true, write `industry`, `industry_code`, `industry_taxonomy` to the organization document. **Keep the original string in an `industry_legacy` field for auditability.**
4. When `industryMatched` is false, write `industry_code = "OTHER"`, `industry_taxonomy = "CUSTOM"` and add the org to a review queue. Do not overwrite the raw label.
5. Re-run the backfill after alias updates; the alias map is the only place that needs to change.

No destructive migration was executed as part of this work.

---

## 7. Recommended follow-ups (not implemented)

1. **Rename `INDUSTRY_ROLE_BLUEPRINTS`** to `ROLE_FAMILY_BLUEPRINTS` (and `industryBlueprints` → `roleBlueprints`) with an API alias for one release; the current name suggests a company-industry taxonomy, but it is a job-family template map.
2. **Thread industry into remaining generation paths.** Recruiter-created interviews are covered. Candidate-generated practice JDs (`candidate_routes.py:1339`) and the behavioral `Domain Context Knowledge` parameter (`interview_params.py:90`) still need an explicit industry input instead of generic "industry-calibrated" wording.
3. **Add industry to job postings** so benchmarks can be grouped by sector, not just by job title.
4. **Support finer granularity later.** Store the NAICS 2-digit sector now; add a nullable `industrySubcode` when a 4/6-digit picker is needed. An ISIC crosswalk can follow for non-US customers.
5. **Surface taxonomy in analytics.** With stable codes, recruiter dashboards can finally show "average score by industry" — impossible with the old free-text field.
6. **Add DB indexes and route/contract tests.** Index `users.industry`, `organizations.industry`, `organizations.industry_code`, `interview_sessions.config.industry_code`, and `rubrics.blueprint_id`; add route tests for `/industries`, profile canonicalization, and blueprint/weight persistence.
7. **Update stale documentation.** `README.md` still documents the old single-field profile contract; regenerate it from the new API contract in Section 5.

---

## 8. Files changed

- Added `backend/core/industry_taxonomy.py`
- Added `backend/tests/test_industry_taxonomy.py`
- Modified `backend/routes/recruiter_routes.py`
- Added `frontend/web/src/lib/industry-taxonomy.ts`
- Added `frontend/web/src/lib/__tests__/industry-taxonomy.test.mjs`
- Modified `frontend/web/src/app/recruiter/profile/page.tsx`
- Modified `frontend/web/src/app/recruiter/rubrics/page.tsx`
- Added this report

Verification also included `npx eslint` on the changed frontend files (warnings only, no errors). Existing uncommitted work elsewhere in the tree was left untouched, and all changes remain uncommitted.
