# Progeni Atlas — API + Interview Attempt Audit (Chrome DevTools Evidence)

**Date:** 2026-11-22  
**Environment:** Production `https://atlas.progeni.live`  
**Browser:** Real Chrome via browser extension, logged in as `Vivekanand Kumar` (`vivekanandkumar0010@gmail.com`)  
**Method:** Chrome DevTools-style network capture (`/api/`, XHR/Fetch, request + response bodies), console capture, and same-origin `fetch(..., { credentials: 'include' })` calls from the page context.  
**Scope:** API/UI consistency, practice interview attempt, recruiter-scheduled interview attempt, scoring/report behaviour, wallet effects, console leakage, and message quality.  
**Related report:** `reports/QA_UIUX_Audit_2026-11-22.md`

---

## 1. Executive summary

I verified the live application through Chrome network/console inspection and then actually ran both interview flows end to end.

### Highest-impact findings

| # | Severity | Finding |
|---|---|---|
| 1 | **Critical** | Recruiter session `dd612247…` is `mode: "real"` but the room forces **10 minutes** while lobby/report APIs and UI say **45 minutes**. |
| 2 | **Critical** | Recruiter finish API returned **overall_score 90** but **recommendation/outcome REJECT**. |
| 3 | **Critical** | After finishing the recruiter interview (1 answered question, score 90, report exists), the room UI says **“Interview Not Scored… closed before any questions were attempted… No scorecard issued… No recruiter was notified.”** All of that is false. |
| 4 | **Critical** | Report APIs for both sessions claim **“No spoken response recorded”** with `null` scores even though answers were submitted and scored 9/9/9. |
| 5 | **High** | Report API hardcodes/derives a **45-minute** screening and generic resume-keyword strengths for a 10-minute practice session. |
| 6 | **High** | Practice UI report shows **88/HIRE** while its own parameter averages are **6.3, 6.0, 6.3 / 10 — all “Needs Growth / Below target.”** |
| 7 | **High** | Question timeout records a 1/1/1 “insufficient” turn and praises it (“Fair point, appreciate you clarifying…”), while the later real answer is stored as an extra history item; `answered_turns` then disagrees with `history.length`. |
| 8 | **High** | Typing an answer and pressing **Start Answer** wipes the typed answer and replaces it with a recording placeholder; pressing **Submit Answer** during recording silently does nothing. |
| 9 | **High** | Role/company/duration are inconsistent across invitations, lobby, room, finish, report, and executive summary. |
| 10 | **Medium** | LiveKit JWT is exposed in the console signalling URL; internal LiveKit node/region/version and MediaPipe/WebGL debug logs are emitted to every candidate console. |

No JavaScript exceptions were observed. Console output was mostly LiveKit/WebRTC/MediaPipe debug information, but it contains security-sensitive connection material.

---

## 2. Chrome inspection setup

### Network capture

```text
action: start
urlFilter: /api/
resourceTypes: XHR, Fetch
bodies: true
```

Captured endpoints included:

- `/api/auth/me`
- `/api/candidate/profile`
- `/api/candidate/notifications`
- `/api/candidate/dashboard`
- `/api/candidate/invitations`
- `/api/candidate/interviews`
- `/api/billing/wallet`
- `/api/billing/wallet/transactions?limit=50`
- `/api/candidate/aptitude/history`
- `/api/ping`
- `/api/candidate/practice-interview`
- `/api/v1/interview-sessions/{id}/lobby-info`
- `/api/v1/interview-sessions/{id}/livekit-media-token`
- `/api/v1/interview-sessions/{id}/lobby-checkin`
- `/api/interview/{id}/state`
- `/api/interview/{id}/media-state`
- `/api/interview/{id}/proctoring/events`
- `/api/interview/{id}/speak`
- `/api/interview/{id}/answer`
- `/api/interview/{id}/finish`
- `/api/v1/interview-sessions/{id}/report`

### Console capture

Console capture was active during both lobby and room flows. Representative entries:

```text
signal connecting to wss://interviewer-5n6344ik.livekit.cloud/rtc/v1?access_token=...&join_request=...
connected to Livekit Server edition: 1, version: 1.13.11, protocol: 19,
  region: India South, nodeId: NM_OHYDERABAD1A_U3nHYzkyyqyH ...
webrtc stats Object
W1122 ... face_landmarker_graph.cc:180 Sets FaceBlendshapesGraph acceleration to xnnpack by default.
GL version: 3.0 ... renderer: WebKit WebGL
INFO: Created TensorFlow Lite XNNPACK delegate for CPU.
```

**Issue:** the LiveKit `access_token` appears in the console URL. Even if redacted by the capture layer here, it is present in the real browser console/network panel and can be copied by anyone with temporary access to the candidate's machine or DevTools.

---

## 3. Baseline API state before attempts

### 3.1 Identity

`GET /api/auth/me` → `200`

```json
{
  "success": true,
  "email": "vivekanandkumar0010@gmail.com",
  "fullName": "Vivekanand Kumar",
  "role": "candidate",
  "user": {
    "isEmailVerified": true,
    "orgId": null,
    "status": "active"
  }
}
```

### 3.2 Wallet

`GET /api/billing/wallet` → `200` (before practice attempt)

```json
{
  "availableCredits": 5.5,
  "consumedCredits": 124.5,
  "chargingEnabled": true,
  "currency": "INR",
  "demoQuota": {
    "completed": 2,
    "maxDurationSeconds": 600,
    "remaining": 0,
    "totalAllowed": 2
  },
  "isLowBalance": false,
  "paidCredits": 0.0,
  "promotionalCredits": 30.0,
  "ratePerMinuteCredits": 0.5,
  "reservedCredits": 0.0
}
```

**Contradiction:** wallet says `demoQuota.remaining: 0` and `chargingEnabled: true`, but lobby UI says **“Free Demo Interview (2 Available)”** and lobby API says `candidateWalletBalance: 100`, `chargingEnabled: false`, `freeDemosRemaining: 2`, `isDemoEligible: true`.

### 3.3 Dashboard/interviews mismatch still present

`GET /api/candidate/dashboard` → readiness `88`, competency scores `86/88/90/92`, `free_demos_remaining: 2`, `has_resume: true`. UI still showed readiness `—`, competencies `0/100`, and incomplete checklist.

`GET /api/candidate/interviews` → completed count `7`, upcoming items including the recruiter session; UI said **“No upcoming interviews.”**

### 3.4 Invitations

`GET /api/candidate/invitations` → `200`, 3 invitations:

| Session id | Company from API | Job title | Duration | Scheduled | Session status |
|---|---|---:|---:|---|---|
| `dd612247-f020-4bd1-ac7b-3e850af5049d` | Enterprise Hiring Partner | Software Engineer Assessment | 45 min | 2026-10-26T10:49:04Z | `scheduled` |
| `932c7356-fa00-434c-a09f-d8f2f43b7080` | Enterprise Hiring Partner | Software Engineer Assessment | 45 min | 2026-10-16T10:38:46Z | `scheduled` |
| `f638e7f2-d0d9-4681-97ee-885188d7c332` | Enterprise Hiring Partner | Software Engineer Assessment | 45 min | 2026-10-15T12:16:00Z | `scheduled` |

The UI/lobby later showed **TechCorp Systems** and **Full-Stack Software Engineer** for `dd612247…`; the room showed **Software Systems Engineer**; the report showed **Software & Systems Engineer**; the finish summary showed **Backend Systems Engineer**.

---

## 4. Practice interview attempt — full trace

### 4.1 Session creation

Started from `/candidate/practice` with:

- Role: `Backend Systems Engineer`
- JD: “Backend engineer with Node.js, PostgreSQL, Redis, REST APIs, Docker and AWS experience. Must design scalable services and discuss trade-offs.”
- Resume: existing parsed `javascript_developer_resume.pdf`

`POST /api/candidate/practice-interview` → `201`

```json
{
  "status": "ready",
  "target_url": "/candidate/interview/830653b2-2bb4-4d47-9fc5-2007c69f64c7/lobby"
}
```

**Session id:** `830653b2-2bb4-4d47-9fc5-2007c69f64c7`

### 4.2 Lobby

Navigated to:

```text
/candidate/interview/830653b2-2bb4-4d47-9fc5-2007c69f64c7/lobby
```

UI text observed:

```text
Checkpoint ID: 830653b2
Pre-Flight Diagnostic Lobby
Camera Ready / Microphone Ready / Interviewer Audio Needs Tap
Network test complete (303 ms RTT)
TECHNICAL SCREENING LOBBY
Backend Systems Engineer
Progeni Atlas Assessment Drive
Free Demo Interview (2 Available)
FREE DEMO
Practice interview included with free tier.
10 MIN CAP
```

`GET /api/v1/interview-sessions/{id}/lobby-info` → `200`

Key fields:

```json
{
  "companyName": "Progeni Atlas Assessment Drive",
  "durationMinutes": 45,
  "jobRole": "Backend Systems Engineer",
  "billing": {
    "billingNotice": "Practice interview included with free tier.",
    "candidateWalletBalance": 100,
    "chargingEnabled": false,
    "freeDemosRemaining": 2,
    "isDemoEligible": true
  }
}
```

**Findings:**

- API `durationMinutes: 45`, UI `10 MIN CAP`, actual room `10` minutes.
- Billing values contradict `/api/billing/wallet`.
- Resume highlights contain a control character `\x7f` before bullets, visible in both UI and API.

`POST /api/v1/interview-sessions/{id}/livekit-media-token` → `200`, returned LiveKit JWT and `wss://interviewer-5n6344ik.livekit.cloud`.

`POST /api/v1/interview-sessions/{id}/lobby-checkin` → `200`

```json
{
  "success": true,
  "roomToken": "...",
  "targetUrl": "/candidate/interview/830653b2-2bb4-4d47-9fc5-2007c69f64c7/room"
}
```

### 4.3 Room entry and visible UI

After enabling camera/mic/audio, confirming the recording consent checkbox, and clicking **Enter Video Interview Room**:

```text
REC 00:07
Stage 1/4 · Introduction & Background
Proctoring Active
09:45
Question time remaining: 01:59 · deadlines continue while you are away.
Interviewer audio ready
Candidate · Speaking (Neural)
<240ms
1080p 60fps
Sarah Chen
PRACTICE DRILL
QUESTION 1 • STAGE: INTRODUCTION & BACKGROUND
YOUR ANSWER:
Interviewer Speaking
LOCALE:
English (India)
English (US)
Hindi (हिंदी)
Start Answer
Submit Answer
```

`GET /api/interview/{id}/state` → `200`

```json
{
  "mode": "practice",
  "duration_minutes": 10,
  "question_duration_seconds": 120,
  "answered_turns": 0,
  "can_answer": true,
  "state": "QUESTION_READY",
  "status": "in_progress",
  "total_turns": 4,
  "turn": 1,
  "question_id": "q1",
  "question": "Hi Vivekanand Kumar, great to meet you! I'm Sarah, leading our technical conversation today for Backend Systems Engineer. To get us started, could you walk me through a complex production engineering challenge you recently tackled using Software Engineering?"
}
```

**UI/message problems in room:**

- `Checkpoint ID` — internal identifier shown to candidate.
- `Proctoring Active`, `<240ms`, `1080p 60fps`, `LOCALE:` — developer/telemetry language.
- Question prompt is duplicated in the main panel and transcript card.
- `YOUR ANSWER: Interviewer Speaking` is semantically wrong; it is not the candidate's answer.
- `PRACTICE DRILL` is fine as a label, but the rest of the room uses production-interview language without explaining the difference.

### 4.4 Answer submission behaviour — UI bug

I filled the answer box with a detailed response, then clicked **Start Answer**.

Before click:

```text
textbox value: "I led a migration of a monolithic Node.js checkout service..."
```

After click:

```text
textbox placeholder/value: "Listening... your spoken words will appear here live..."
button: Stop Recording → later reverted to Start Answer
YOUR ANSWER: Recording Answer (Listening)
```

The typed answer was wiped. Clicking **Submit Answer** while in this recording state produced **no `/answer` request** and no state change (`answered_turns` remained `0`).

I re-filled the textbox and clicked **Submit Answer** again. The browser tab then became unresponsive, but a separate tab proved the API call had succeeded.

**Severity: High.** A candidate who types instead of speaking loses the answer with no warning, and submitting while recording silently fails.

### 4.5 Successful answer and adaptive scoring

`POST /api/interview/{id}/answer` → `200`

Request body:

```json
{
  "answer": "I led a migration of a monolithic Node.js checkout service to isolated services. We used traces and logs to find the bottleneck, split payment and inventory paths, added PostgreSQL indexes and Redis caching with explicit invalidation, and put REST calls behind timeouts and idempotent retries. We rolled out with a feature flag and canary, monitored p95 latency and error rate, and reduced p95 from 900ms to 240ms while keeping errors below 0.2 percent. The main trade-off was eventual consistency for inventory reads, handled with idempotent commands and reconciliation.",
  "question_id": "q1"
}
```

Response highlights:

```json
{
  "answered_turns": 1,
  "scores": { "correctness": 9, "depth": 8, "relevance": 9 },
  "action_decision": "PROBE_FURTHER",
  "evaluator_feedback": "Candidate gave a concrete, production-grade example of a monolith split, mentioning telemetry, caching invalidation, timeouts, idempotency, and gradual rollouts.",
  "interviewer_response": "That's a solid outcome dropping p95 down to 240ms, and managing inventory consistency during a split can definitely get tricky.",
  "is_follow_up": true,
  "question_id": "q1-f1",
  "question": "How did you handle the edge case where an idempotent retry arrived out of order or collided with a concurrent transaction during the reconciliation phase?"
}
```

The evaluator correctly recognized the answer and generated a relevant follow-up.

### 4.6 Follow-up timeout + late answer inconsistency

While the follow-up timer expired before the next API submission, the backend recorded:

```json
{
  "answer": "No response recorded within the allotted question time limit.",
  "intent": "insufficient",
  "scores": { "correctness": 1, "depth": 1, "relevance": 1 },
  "evaluator_feedback": "Candidate did not provide a substantive response within the allotted time.",
  "interviewer_response": "Fair point, appreciate you clarifying how that was structured under the hood.",
  "is_follow_up": true
}
```

Then my submitted follow-up answer was stored as a third history item:

```json
{
  "scores": { "correctness": 9, "depth": 9, "relevance": 9 },
  "action_decision": "PASS",
  "evaluator_feedback": "Candidate provided a comprehensive, technically sound explanation using a version column, unique constraints, SELECT FOR UPDATE, and reconciliation against a ledger..."
}
```

Resulting state:

```json
{
  "answered_turns": 2,
  "historyLength": 3,
  "current_stage": "Introduction & Background Ã‚Â· Follow-up",
  "turn": 3,
  "question_id": "q3"
}
```

**Findings:**

1. `answered_turns: 2` disagrees with `history.length: 3`.
2. The “no response” turn receives **praise** instead of a neutral timeout message.
3. The timeout turn is scored `1/1/1`, then the real answer is scored `9/9/9`; both remain in history and both drive the report.
4. `current_stage` contains mojibake: `Ã‚Â·` instead of `·`.
5. The `feedback` field described the previous question (“PostgreSQL indexing, caching layers…”) while `question`/`next_question` jumped to multi-region scaling — the feedback and question are out of sync.

### 4.7 Finish and report

`POST /api/interview/{id}/finish` → `200` (request needed >30s; UI polling eventually showed `finished: true`, `state: COMPLETED`).

`GET /api/v1/interview-sessions/{id}/report` → `200` returned:

```json
{
  "overallScore": 88,
  "hiringRecommendation": "HIRE",
  "jobContext": {
    "durationMinutes": 45,
    "roleTitle": "Backend Systems Engineer"
  },
  "executiveSummary": "Candidate Vivekanand Kumar demonstrated technical competence during the 45-minute AI technical screening. Key strengths: Software Engineering, System Design, Problem Solving, Web Development.",
  "turnReviews": [
    {
      "candidateAnswerSummary": "No spoken response recorded.",
      "evaluatorFeedback": "Evaluated against role standards.",
      "scores": {
        "correctness": null,
        "depth": null,
        "relevance": null
      },
      "code_language": "python"
    }
  ],
  "verifiedStrengths": [
    "Keyword coverage: Software Engineering, System Design, Problem Solving, Web Development.",
    "Evaluated against role-specific competency rubric."
  ],
  "targetedGrowthAreas": [
    "Deepen depth on: Software Engineering, System Design."
  ],
  "proctoringIntegritySummary": {
    "flagged": true,
    "overallIntegrityScore": 60,
    "warningCount": 10,
    "eventCounts": { "face_present": 3, "leaning": 7 },
    "suspiciousEvents": [
      { "formattedTime": "00:00", "timestampSec": 0, "severity": "low", "title": "Face present in frame." },
      { "formattedTime": "00:00", "timestampSec": 0, "severity": "low", "title": "Sustained head/body lean detected." }
    ]
  }
}
```

**Report API problems:**

- Practice session was 10 minutes; report says **45-minute**.
- Answers were submitted and scored 9/8/9 and 9/9/9; report says **no spoken response** and scores `null`.
- Strengths are resume keywords, not evaluated evidence.
- `code_language: "python"` appears although no code was submitted.
- All 10 proctoring events have `timestampSec: 0` / `00:00` — clearly broken timestamps.
- `face_present` is listed as a suspicious event.

The rendered report page showed a different, richer narrative:

```text
OVERALL COMPETENCY RATING
88 / 100
HIRE

Parameter #1 Relevance — Needs Growth — 6.3/10 — Below target
Parameter #2 Technical Depth — Needs Growth — 6.0/10 — Below target
Parameter #3 Correctness & Accuracy — Needs Growth — 6.3/10 — Below target

System Design & Architecture 90%
Database & Storage Management 92%
Caching & Latency Optimization 85%
Reliability & Problem Solving 80%

Turn #1 8.7/10
Turn #2 9/10
Turn #3 Marks pending
Turn #4 Marks pending
```

**Critical inconsistency:** the UI awards **88/HIRE** while every parameter is below the stated `7.0+` target. The UI also says “No percentile rank or proctoring metrics are shown because they are not available to you,” while the API returns an integrity score and proctoring events. That hiding is acceptable, but the reason is inaccurate.

### 4.8 Wallet effect

After practice finish:

```json
{
  "availableCredits": 2.5,
  "consumedCredits": 127.5,
  "isLowBalance": true,
  "demoQuota": { "completed": 2, "remaining": 0 }
}
```

Latest transaction:

```json
{
  "entryType": "interview_settlement",
  "amountCredits": -3,
  "balanceAfter": 2.5,
  "reason": "Verified AI Screening Settlement (3 cr, 6m pro-rated)",
  "title": "Interview Settlement: Backend Systems Engineer",
  "sessionId": "830653b2-2bb4-4d47-9fc5-2007c69f64c7"
}
```

`3 cr / 6 min = 0.5 cr/min`, matching the wallet API `ratePerMinuteCredits: 0.5`. Older ledger entries still show `2 cr/min`, confirming the historical rate mismatch noted in the first audit.

**Issue:** despite “FREE DEMO” and `freeDemosRemaining: 2` in the lobby, the practice session consumed 3 credits and flipped the wallet to low balance.

---

## 5. Recruiter-scheduled interview attempt — full trace

### 5.1 Target

Direct lobby attempt:

```text
/candidate/interview/dd612247-f020-4bd1-ac7b-3e850af5049d/lobby
```

Session came from the invitations API:

```json
{
  "company_name": "Enterprise Hiring Partner",
  "job_title": "Software Engineer Assessment",
  "message": "Invited for Software Engineer",
  "session": {
    "id": "dd612247-f020-4bd1-ac7b-3e850af5049d",
    "duration_minutes": 45,
    "scheduled_at": "2026-10-26T10:49:04.022763+00:00",
    "status": "scheduled"
  }
}
```

### 5.2 Lobby API/UI

`GET /api/v1/interview-sessions/{id}/lobby-info` → `200`

```json
{
  "companyName": "TechCorp Systems",
  "jobRole": "Full-Stack Software Engineer",
  "durationMinutes": 45,
  "billing": {
    "billingNotice": "Practice interview included with free tier.",
    "candidateWalletBalance": 100,
    "chargingEnabled": false,
    "freeDemosRemaining": 2,
    "isDemoEligible": true
  },
  "evaluationRubricOverview": [
    "Software Engineering Architecture & Systems Design",
    "System Design Implementation & Problem Solving",
    "Code Quality, Testing & Modularity",
    "Behavioral Dynamics & Technical Articulation"
  ]
}
```

UI showed:

```text
TECHNICAL SCREENING LOBBY
Full-Stack Software Engineer
TechCorp Systems
Scheduled 11/22/2026, 6:15:52 PM
Free Demo Interview (2 Available)
FREE DEMO
10 MIN CAP
```

**Findings:**

- API invitations company `Enterprise Hiring Partner` vs lobby `TechCorp Systems`.
- API/invitation duration `45` vs UI `10 MIN CAP`.
- A recruiter-scheduled real interview is presented as a **free demo / practice included with free tier**.
- Same control character `\x7f` in resume highlights.

Media token and checkin APIs behaved like the practice flow:

```text
POST /api/v1/interview-sessions/{id}/livekit-media-token → 200 (JWT + LiveKit URL)
POST /api/v1/interview-sessions/{id}/lobby-checkin → 200 (roomToken + targetUrl)
```

### 5.3 Room entry

After media unlock and consent:

`GET /api/interview/{id}/state` → `200`

```json
{
  "mode": "real",
  "duration_minutes": 10,
  "question_duration_seconds": 120,
  "answered_turns": 0,
  "can_answer": true,
  "state": "QUESTION_READY",
  "status": "in_progress",
  "total_turns": 4,
  "question": "Hi Vivekanand Kumar, great to meet you! I'm Sarah, leading our technical conversation today for Software Systems Engineer. To get us started, could you walk me through a complex production engineering challenge you recently tackled using Software Engineering?"
}
```

UI:

```text
Stage 1/4
Introduction & Background
No Face
09:52
Question time remaining: 01:59
Sarah Chen
QUESTION 1 • STAGE: INTRODUCTION & BACKGROUND
```

**Findings:**

- `mode: "real"` confirms this is the recruiter-scheduled flow.
- Duration collapsed from 45 to **10 minutes**.
- Proctoring badge says **No Face** while the lobby reported camera/mic ready.
- Role name changed again: **Software Systems Engineer**.
- `GET /api/interview/{id}/proctoring/events` returned `{ "flagged": false, "warningCount": 3 }` while the UI showed `No Face` — a visible warning not reflected as flagged.

### 5.4 Answer and adaptive next question

`POST /api/interview/{id}/answer` → `200`

```json
{
  "answered_turns": 1,
  "mode": "real",
  "scores": { "correctness": 9, "depth": 9, "relevance": 9 },
  "action_decision": "PASS",
  "evaluator_feedback": "The candidate gave a strong, structured answer covering monolith decomposition, observability with OpenTelemetry, PostgreSQL indexing, Redis caching with invalidation, idempotency, canary deployments, and incident mitigation via request coalescing.",
  "interviewer_response": "That's a very thorough breakdown, especially handling that cache stampede with request coalescing.",
  "next_question": {
    "question_id": "q2",
    "stage": "Core Architecture & Coding",
    "text": "Building on how you handled those PostgreSQL indexes and Redis caching, how do you typically approach database indexing and latency optimization when query volumes surge in a larger system design?"
  }
}
```

UI updated correctly after polling:

```text
Stage 2/4 · Core Architecture & Coding
QUESTION 2 ...
Building on how you handled those PostgreSQL indexes and Redis caching...
```

### 5.5 Finish response — score/recommendation contradiction

`POST /api/interview/{id}/finish` → `200`

```json
{
  "mode": "real",
  "finished": true,
  "state": "COMPLETED",
  "answered_turns": 1,
  "overall_score": 90,
  "recommendation": "REJECT",
  "outcome": "REJECT",
  "duration_minutes": 10,
  "total_turns": 4,
  "turn": 4,
  "executive_summary": "Vivekanand Kumar completed 1 interactive technical interview stages for the Backend Systems Engineer role, covering Introduction & Background and achieving an overall score of 90.0/100. Candidate demonstrated exceptional technical depth and clear systems intuition with assessed metrics: Relevance 9.0/10, Technical Depth 9.0/10, and Correctness 9.0/10.",
  "competencies": [
    {
      "competency": "Introduction & Background",
      "score": 90,
      "weight": 100,
      "evidence": "Evaluated directly from candidate answers in Introduction & Background (average 9.0/10)."
    }
  ],
  "strengths": [
    "Strong performance in Introduction & Background ('Hi Vivekanand Kumar, great to meet you! I'm Sarah, leading our technic...'): demonstrated structured reasoning and comprehensive technical delivery (score 90%).",
    "Prompt relevance: answers directly addressed interview prompts with focused detail (9.0/10).",
    "Factual correctness: demonstrated accurate technical knowledge of protocols and tools (9.0/10)."
  ],
  "concerns": [
    "Explore high-scale resilience patterns and automated canary rollback procedures in production."
  ]
}
```

**Findings:**

1. **Score 90 but REJECT** — no rule or explanation reconciles them.
2. Executive summary says **Backend Systems Engineer**, which matches neither the lobby (`Full-Stack Software Engineer`) nor the room (`Software Systems Engineer`) nor the report (`Software & Systems Engineer`).
3. “completed 1 interactive technical interview stages” — grammar error.
4. Competency `weight: 100` is not a fraction and conflicts with the 4-pillar rubric in lobby (`0.35/0.25/0.2/0.2`-style weights in other surfaces).
5. `strengths[0]` includes the **question text** inside a candidate-strength sentence.
6. `concerns` is generic and not derived from the answered content.

### 5.6 Recruiter report API

`GET /api/v1/interview-sessions/{id}/report` → `200`

```json
{
  "overallScore": 90,
  "hiringRecommendation": "REJECT",
  "jobContext": {
    "companyName": "TechCorp Systems",
    "durationMinutes": 45,
    "roleTitle": "Software & Systems Engineer"
  },
  "executiveSummary": "Candidate Vivekanand Kumar demonstrated technical competence during the 45-minute AI technical screening. Key strengths: Software Engineering, System Design, Problem Solving, Web Development.",
  "turnReviews": [
    {
      "candidateAnswerSummary": "No spoken response recorded.",
      "evaluatorFeedback": "Evaluated against role standards.",
      "scores": {
        "correctness": null,
        "depth": null,
        "relevance": null
      },
      "code_language": "python"
    }
  ],
  "proctoringIntegritySummary": {
    "flagged": true,
    "overallIntegrityScore": 60,
    "warningCount": 10,
    "eventCounts": {
      "leaning": 1,
      "no_face": 5,
      "tab_switch": 4
    },
    "suspiciousEvents": [
      { "title": "Interview document became hidden.", "severity": "medium", "timestampSec": 0 },
      { "title": "No face detected continuously for at least two seconds.", "severity": "low", "timestampSec": 0 }
    ]
  },
  "verifiedStrengths": [
    "Keyword coverage: Software Engineering, System Design, Problem Solving, Web Development.",
    "Evaluated against role-specific competency rubric."
  ]
}
```

**Findings:**

- Same “45-minute” and “No spoken response” bugs as the practice report.
- Role is now **Software & Systems Engineer** (fourth variant).
- Proctoring report claims 4 tab switches / 5 no-face events, all at `00:00`, and integrity `60`, despite the room-level summary saying `flagged: false, warningCount: 3`.
- Generic resume-keyword strengths again replace actual evidence.
- `hiringRecommendation: REJECT` is preserved without explaining the 90 score.

### 5.7 Post-finish room UI — factually wrong message

After finish, the same room URL rendered:

```text
Interview Not Scored

This interview session was closed before any questions were attempted. You were NOT charged and nothing has been submitted for evaluation.

No charge • No scorecard issued • No recruiter was notified

Return to Candidate Dashboard
```

This is contradicted by:

- `answered_turns: 1`
- `scores: 9/9/9`
- `overall_score: 90`
- `finish` response with `state: COMPLETED`
- `/api/v1/interview-sessions/{id}/report` returning a completed report with `hiringRecommendation: REJECT`

**Severity: Critical.** A candidate is told no evaluation happened when it did. A recruiter-facing system parent is told no recruiter was notified when a report exists.

### 5.8 Wallet effect for recruiter session

No candidate settlement appeared for `dd612247…`; balance remained `2.5` after the practice charge. That part is consistent with an org/recruiter-billed session, but the UI still called it a **free demo** and later claimed **“You were NOT charged”** in a contradictory context.

---

## 6. Cross-surface consistency matrix

| Data point | Invitations API | Lobby UI | Lobby API | Room UI/state | Finish API | Report API |
|---|---|---|---|---|---|---|
| Company | Enterprise Hiring Partner | TechCorp Systems | TechCorp Systems | — | — | TechCorp Systems |
| Role | Software Engineer Assessment | Full-Stack Software Engineer | Full-Stack Software Engineer | Software Systems Engineer | Backend Systems Engineer | Software & Systems Engineer |
| Duration | 45 | 10 MIN CAP | 45 | 10 | 10 | 45 |
| Billing | — | Free Demo, 2 available | chargingEnabled false, balance 100 | — | — | — |
| Score | — | — | — | live 9/9/9 | 90 / REJECT | 90 / REJECT |
| Answer captured | — | — | — | yes | yes | “No spoken response recorded” |

---

## 7. Message audit — user-friendly vs developer-friendly

| Current message | Where | Problem | Suggested user-friendly rewrite |
|---|---|---|---|
| `Checkpoint ID: 830653b2` | Lobby | Internal ID with no purpose for candidate | `Your session is ready. Reference: 830653b2` |
| `10 MIN CAP` | Lobby | Abbreviated, unclear | `This interview lasts 10 minutes.` |
| `Free Demo Interview (2 Available)` + `FREE DEMO` | Lobby | Contradicts wallet and actual deduction | `This practice session is included in your plan.` or `This session will use 3 credits.` |
| `Proctoring Active` | Room | Surveillance framing, no explanation | `Recording and focus checks are on. Keep your face visible and stay on this tab.` |
| `<240ms` / `1080p 60fps` | Room | Raw telemetry | `Your connection and video quality look good.` |
| `LOCALE:` | Room | Developer label | `Speech language` |
| `YOUR ANSWER: Interviewer Speaking` | Room | Wrong attribution | `Waiting for the interviewer to finish speaking…` |
| `Listening... your spoken words will appear here live...` replacing typed text | Room | Silent data loss | `Recording started. Anything you type will be kept; speak or type your answer.` |
| `No response recorded within the allotted question time limit.` + `Fair point, appreciate you clarifying…` | Follow-up | Praises no answer | `Time was up for that question. Let's move on.` |
| `Interview Not Scored… No scorecard issued… No recruiter was notified` | Post-finish | False | `Interview submitted. Your scorecard is being prepared.` |
| `No spoken response recorded.` / `Evaluated against role standards.` | Report | False and generic | Use the real answer summary and evaluator feedback from `/answer`. |
| `Keyword coverage: Software Engineering, System Design…` | Report | Exposes resume parsing, not performance | `Strong coverage of backend decomposition, caching, and concurrency control in your answers.` |
| `Interview document became hidden.` at `00:00` | Report | Broken timestamp, alarming wording | `Leaving the interview tab was detected during the session.` with real time. |
| `Face present in frame.` listed as suspicious | Report | Normal behaviour flagged | Remove from suspicious events. |
| `completed 1 interactive technical interview stages` | Finish summary | Grammar | `completed 1 interview stage.` |
| `Strong performance … ('Hi Vivekanand Kumar, great to meet you!...')` | Strength | Quotes interviewer, not candidate | Quote the candidate's answer or omit quote. |

---

## 8. Prioritized fix list

### P0 — before any real candidate/recruiter use

1. Make recruiter-scheduled interviews use the scheduled duration end to end; stop hardcoding 10 minutes in `/api/interview/{id}/state`.
2. Remove the score/recommendation contradiction: derive `recommendation` from `overall_score` and documented thresholds, or show the threshold rationale.
3. Fix `POST /finish` and room redirect so completed sessions never show **“Interview Not Scored / no scorecard / no recruiter notified.”**
4. Fix report generation to use `history[].answer`, `scores`, and `evaluator_feedback` from the answer API instead of placeholder “No spoken response” rows.
5. Stop storing timeout and late answer as two independent scored turns; reconcile `answered_turns`, `history`, and report turn reviews.
6. Remove the LiveKit JWT from console-visible signalling URLs and rotate any potentially exposed tokens.

### P1 — high

7. Preserve typed answers when **Start Answer** is clicked; disable **Submit Answer** with a clear reason while recording, or auto-stop recording before submit.
8. Unify role/company/duration across invitations, lobby, room, finish, wallet transaction, and report.
9. Align billing messages with wallet state: no “free demo” when quota is 0 and charging is enabled.
10. Fix proctoring timestamps and event classification; do not flag `face_present`.
11. Replace raw telemetry strings with human-readable status messages.
12. Remove control character `\x7f` from resume highlights before storing/rendering.
13. Fix mojibake in `current_stage` (`Ã‚Â·` → `·`).

### P2 — medium

14. Stop logging LiveKit node/region/version and MediaPipe/WebGL internals to candidate consoles.
15. Deduplicate the question prompt in the room.
16. Make report UI parameter scores consistent with overall score and recommendation, or explain the weighting.
17. Replace generic “Evaluated against role standards” / “Keyword coverage” with concrete evidence.
18. Add explicit “Practice” vs “Recruiter-scheduled” terminology throughout; do not mix “PRACTICE DRILL” with real-session language.

---

## 9. Test cases executed (API/interview-specific)

| # | Test | Result |
|---|---:|---|
| 1 | Capture all `/api/` XHR/Fetch with bodies during 7 candidate pages | Pass (52 exchanges captured) |
| 2 | Verify auth identity via `/api/auth/me` | Pass |
| 3 | Compare dashboard API vs UI readiness/competency | **Fail** |
| 4 | Compare invitations/interviews API vs UI upcoming list | **Fail** |
| 5 | Compare wallet API vs lobby billing fields | **Fail** |
| 6 | Create practice interview via UI/API | Pass (201) |
| 7 | Lobby media token + checkin | Pass (200) |
| 8 | Enter practice room with media + consent | Pass |
| 9 | Type answer then press Start Answer | **Fail — answer wiped** |
| 10 | Submit while recording | **Fail — no request, no state change** |
| 11 | Submit typed answer via API/UI after recording | Pass (200, scored) |
| 12 | Follow-up generation | Pass |
| 13 | Follow-up timeout then late answer | **Fail — duplicate/contradictory turns** |
| 14 | Finish practice session | Pass with slow response |
| 15 | Fetch practice report API | **Fail — placeholder/fake data** |
| 16 | Render practice report UI | **Fail — score threshold contradiction** |
| 17 | Verify wallet settlement for practice | Pass (-3 cr @ 0.5/min; messaging contradiction) |
| 18 | Open recruiter-scheduled lobby directly | Pass |
| 19 | Compare recruiter invitation/lobby/room role and duration | **Fail** |
| 20 | Enter recruiter room (`mode: real`) | Pass |
| 21 | Submit one recruiter answer | Pass (9/9/9) |
| 22 | Finish recruiter session | **Fail — 90 but REJECT** |
| 23 | Fetch recruiter report API | **Fail — placeholder/fake data** |
| 24 | Check post-finish recruiter room message | **Fail — false “not scored”** |
| 25 | Check console for errors/leaks | Partial — no errors, but JWT/internal logs exposed |
| 26 | Check tab stability during UI submit | **Fail — tab froze; API had succeeded** |

---

## 10. Limitations / not tested

- **Login, signup, logout, OTP/password reset** were not tested: the only active session is httpOnly and logging out would prevent restoration.
- **Payments/recharge** were not tested because they involve real money.
- Only one Chrome profile, one candidate account, and production data were used.
- Attempting the interviews modified production data: two sessions were created/completed and 3 credits were consumed.
- The practice room tab became unresponsive after the first UI submit; API state from a second tab was used as source of truth.

---

## 11. Artifacts

- Session ids:
  - Practice: `830653b2-2bb4-4d47-9fc5-2007c69f64c7`
  - Recruiter-scheduled: `dd612247-f020-4bd1-ac7b-3e850af5049d`
- Wallet settlement txn: `tx-interview-830653b2-2bb4-4d47-9fc5-2007c69f64c7`
- Dossier ids seen in reports: `TP-2026-830653`, `TP-2026-DD6122`
- LiveKit host observed: `wss://interviewer-5n6344ik.livekit.cloud`
- LiveKit node observed: `NM_OHYDERABAD1A_*`, region `India South`, version `1.13.11`, protocol `19`
- Initial audit: `reports/QA_UIUX_Audit_2026-11-22.md`
