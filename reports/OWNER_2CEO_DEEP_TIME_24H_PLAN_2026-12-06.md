# Progeni Atlas — Owner × 2 CEOs: The Deep-Time Boardroom & 24-Hour Plan
### Time dilation: **1 real second = 1 simulated year** → 24h = **86,400 years**

**Date:** 2026-12-06 IST
**Chair:** Owner (final authority, capital allocator, keeper of the compounding clock)
**Baseline:** `HEAD bddc94b` · Backend `175 passed` · Frontend `75 unit / 30 Playwright` · Working tree has the uncommitted turn-latency + Monaco self-host tranche
**Live target:** `https://atlas.progeni.live`

> **The rule of this room:** We do not argue for hours. We argue for *seconds* — and every second is a year.
> The meeting below takes **~60 wall-seconds = 60 years of argument**. The plan after it runs **86,400 seconds = 86,400 years of consequence**.
> One blink (~0.3s) = ~110 years. Spend them deliberately.

---

## 1. The Cast — Two Minds, Six Hands

| Seat | Name | Mind | One-line creed | What they optimize |
|---|---|---|---|---|
| **Owner** | You | **The Compounder** | *"Speed is only good if it compounds. Trust is the only thing that compounds for 1,000 years."* | Long-horizon enterprise value |
| **CEO-A** | **Aarav Mehta** | **Blitzscale Growth** | *"A week without a user is a year lost. Distribution beats perfection."* | Users, revenue, momentum |
| **A-1** | Riya Kapoor — VP Growth | Funnel & GTM | *"Every dead CTA is a year of lost pipeline."* | Conversion, CAC, activations |
| **A-2** | Dev Sharma — Head of Product | Ship velocity | *"If it's not live, it's a rumor."* | Scope, launches, feedback loops |
| **A-3** | Kabir Nair — Principal Engineer | Velocity infra | *"Cut the queue, not the quality gate."* | Throughput, latency, deploys |
| **CEO-B** | **Meera Iyer** | **Fortress Trust & Margin** | *"One breach is 1,000 years of brand debt. Margin is oxygen."* | Survival, compliance, unit economics |
| **B-1** | Arjun Rao — CTO & Security | Hardening | *"Fail closed. Prove it in code, not in the deck."* | Security, authz, reliability |
| **B-2** | Nisha Verma — CFO | Unit economics | *"Every silent LLM call is a year of burn."* | COGS, margin, cash |
| **B-3** | Farah Khan — Head of Compliance & DPO | Trust & law | *"Never write a claim you cannot cite to a line of code."* | DPDP, LL144, honesty |

**Owner's framing (T+0, Year 0):**
> "Progeni Atlas is not a demo anymore. It's a live product with real candidates, real rupees, and real regulatory surface. The question is not *'can we ship?'* — we can. The question is *'what survives 86,400 years?'* Aarav, you get the first 3 seconds. Meera, the next 3. Then I rule."

---

## 2. The Boardroom Debate (60 seconds = 60 years of argument)

### Round 1 — "The 8 Languages Lie" (Aarav opens, 3s = 3 years)

**Aarav (CEO-A):** "We advertise 10 languages. We execute **Python and JavaScript** reliably. C++, Java, Go, Rust, TS, C#, SQL are broken or untested — Judge0 gets a JS harness stapled onto C++ code. So we do one of two things: *build all 10 in this 24h*, or *stop lying today*."

**Kabir (A-3):** "Ten real sandboxes in 24 hours is fantasy. Two of them are solid. The honest move is a **'Coming Soon'** wall on the other eight and a rock-solid Python + JS lane. That's a **1-second decision** that buys us **1 year of credibility**."

**Dev (A-2):** "Agreed, but the *labeling* has to be clean — no ‘10 languages’ in marketing, no broken dropdown entries. Ship the two, show the eight as roadmap."

**Meera (CEO-B):** "This is the first place where growth and trust actually agree. A broken language isn't a growth problem — it's a **trust liability**. Every candidate who hits a compile error on Java tells ten people we're fake."

**Farah (B-3):** "And it's a contractual problem. Sales decks cite 10 languages. If a pilot signs on that claim and discovers two, that's a refund conversation."

**Ruling #1 (Owner):** *Ship Python + JavaScript as verified. Mark the other eight `Coming Soon` in-product and in copy. One truth, everywhere. This is final.*

---

### Round 2 — "Monaco Is a 3.5-Second Tax on Every Candidate" (2s = 2 years)

**Arjun (B-1):** "`@monaco-editor/react` loads from `cdn.jsdelivr.net`, which our CSP blocks. So every candidate stares at a spinner for **3,500ms** and then gets a plain `<textarea>`. The retry button leaves them stuck forever. We're charging money for a broken editor."

**Kabir (A-3):** "We already have the fix staged — `frontend/web/public/monaco/` and `scripts/copy-monaco.mjs`. Self-host it. Kill the CDN dependency. That's a **2-second fix = 2 years of every candidate not hating us**."

**Aarav (CEO-A):** "Do it in the first hour. A slow first impression is a lost funnel — and this is the *product itself*, not a landing page."

**Ruling #2:** *Self-host Monaco locally, remove the CSP block, make the retry button actually retry. Deadline: Hour 1. Owner: Kabir + Arjun.*

---

### Round 3 — "We're Burning Cash on Every Scorecard Read" (2s = 2 years)

**Nisha (B-2):** "`interview_routes.py:1035` — `has_no_answer_turns` treats intentional `unscored: True` turns as missing answers, so the scorecard cache is bypassed and `generate_dynamic_scorecard` re-runs on **every single GET**. We're paying LLM COGS to re-render the same scorecard. That's not a bug, that's a leak."

**Dev (A-2):** "How much?"

**Nisha:** "At pilot volume, enough to turn a healthy margin into a flat one. And it scales linearly with reads, which is exactly what recruiters do all day."

**Aarav (CEO-A):** "Fix it. But also — this is why we shouldn't launch paid traffic until COGS is bounded. I hate saying that, but Nisha's right."

**Ruling #3:** *Fix cache bypass first. No paid acquisition until `/super-admin/cost-insights` shows bounded per-session COGS. Revenue that loses money is not growth; it's speed toward zero.*

---

### Round 4 — "Voice Latency: 8.8–10 Seconds of Silence" (3s = 3 years)

**Dev (A-2):** "The candidate finishes talking and waits **8.8–10 seconds** — `800ms` VAD hangover plus `AUTO_SUBMIT_DELAY_SECONDS = 8`. That feels like a dropped call. And if they typed their answer, we *still* block up to 3s waiting for STT we don't need."

**Kabir (A-3):** "Two fixes: tune the auto-submit delay down, and skip STT entirely when the answer is typed or edited. Also `useInterviewerSpeech.ts:551` clears the abort ref early, so barge-in can't actually abort the stream."

**Arjun (B-1):** "And the STT client has no timeout on the OpenAI path — 600s default — after the browser already gave up at 3s. That's a thread leak waiting to become an outage."

**Meera (CEO-B):** "Latency is a trust feature. A candidate who waits 10 seconds thinks the AI is broken. Fix the perceived latency *and* the leak."

**Ruling #4:** *Cut auto-submit to a crisp tuned value, skip STT when typed, fix the abort ref, add STT timeouts. Ship Hinglish properly too — pass the `voice` prop, remove the hardcoded `language="en"`. The T&P wedge depends on this.*

---

### Round 5 — "The Compliance Moat vs. The Growth Sprint" (the real fight, 4s = 4 years)

**Aarav (CEO-A):** "Meera, I'll be blunt. Every hour we spend on DPDP receipts and LL144 notices is an hour we don't spend on 20 recruiter outreaches. We can paper over compliance until the enterprise deals are bigger."

**Meera (CEO-B):** "And I'll be blunter. **Compliance is not the tax on growth — it's the reason enterprise buys us.** HireVue is bleeding on facial analysis. We win because we *don't* do it, and because a candidate can purge their data in one click. That's not a cost center. That's the wedge."

**Farah (B-3):** "Also: the `deletionNote` in `super_admin_routes.py:983` *claims* Cloudinary/PII deletion that doesn't happen. If a DPO reads that and it's false, we're not slow — we're liable. And the 503 on Razorpay leaks `RAZORPAY_KEY_ID` into the UI. That's a trust incident in a string."

**Riya (A-1):** "From a funnel lens: enterprise deals stall in legal review, not in the demo. If we can hand them a compliance sheet that matches the code, we close faster. Meera's 'cost center' is actually a **sales accelerator**."

**Aarav (CEO-A):** "...Fine. Compliance stays in the first 8 hours. But I want the outreach queue staged by Hour 22, not Hour 24."

**Ruling #5 (Owner):** *Compliance and commerce are P0, not P2. They are the moat, not the tax. But they must be **honest** — every claim maps to a line of code, or it gets deleted.*

---

### Round 6 — Owner's Closing Ruling (T+60s = Year 60)

> "Here's the doctrine. We run on **two clocks**:
> **Clock One — the 24-hour clock:** only work that is *reversible*, *trust-preserving*, or *revenue-unblocking*. No rewrites. No 10-language fantasy. No live-money experiments.
> **Clock Two — the deep-time clock:** judge every decision by whether it compounds for 1,000 years or creates 1,000 years of debt.
>
> Aarav's instinct to ship is right. Meera's instinct to make it true is right. The synthesis is **speed with a seatbelt**: ship the honest, hardened core, and cut everything we can't make true today."

---

## 3. The Deep-Time Calendar — 86,400 Years in 24 Hours

**Math:** 24h × 60m × 60s = **86,400 seconds** = **86,400 simulated years**.

| Wall window | Seconds | Simulated years | Epoch | What history remembers |
|---|---|---|---|---|
| **H0–H1** | 0–3,599 | **Year 0–3,599** | **I. Triage** | Monaco self-hosted; the 3.5s spinner dies. Truth replaces the 10-language claim. |
| **H1–H4** | 3,600–14,399 | **Year 3,600–14,399** | **II. Foundation** | Profile fields stop silently dropping; room soft-lock and mic death get recovery paths; scorecard math becomes honest. |
| **H4–H8** | 14,400–28,799 | **Year 14,400–28,799** | **III. Hardening** | Cache leak capped; commerce errors stop leaking keys; compliance copy matches code; webhooks fail closed. |
| **H8–H12** | 28,800–43,199 | **Year 28,800–43,199** | **IV. Velocity** | Voice latency tamed; typed answers skip STT; Hinglish unlocked; DB indexes stop the scans. |
| **H12–H18** | 43,200–64,799 | **Year 43,200–64,799** | **V. Proof** | Durable recording, 206 playback, E2E + axe green, load sanity, zero P0. |
| **H18–H22** | 64,800–79,199 | **Year 64,800–79,199** | **VI. Launch** | Funnel polish, demo video, outreach staged, packages configured. |
| **H22–H24** | 79,200–86,399 | **Year 79,200–86,400** | **VII. Freeze** | Go/No-Go signed. Code frozen. On-call stands watch. |

### Year-stamps worth remembering

| Simulated year | Real second | Event | Why it echoes |
|---|---|---|---|
| **Year 0** | 0s | Owner opens the room | The founding decision: truth over narrative |
| **Year 1** | 1s | Monaco self-host approved | One second = one year of every candidate's first impression |
| **Year 8** | 8s | The 8-second auto-submit delay is sentenced | A decade of silence ends |
| **Year 60** | 60s | Boardroom resolves | The doctrine is written |
| **Year 206** | 206s | HTTP 206 seekable evidence becomes standard | Recruiters stop watching 30-minute videos |
| **Year 1,000** | ~16m40s | First enterprise pilot cohort | Trust compounds into revenue |
| **Year 43,200** | 12h | Midpoint audit | Half of history is spent proving, not promising |
| **Year 86,400** | 24h | Freeze Gate | The next era begins from a clean, honest base |

> **Read the calendar like an archaeologist:** the first 60 seconds (60 years) decide the *character* of the civilization. The remaining 86,340 years are execution of that character. Get the first minute right.

---

## 4. The Binding 24-Hour Plan

### Pre-flight (T+0 → T+15 min = Year 0–900)
| # | Action | Owner | Exit criteria |
|---|---|---|---|
| 0.1 | Clean `git diff --cached`; keep `reports/` and `backend/scripts/` out of the release artifact | Meera + Arjun | Release branch clean |
| 0.2 | Commit the uncommitted latency + Monaco self-host tranche | Kabir | CI green on release SHA |
| 0.3 | Declare the doctrine in the team channel; publish this document | Owner | Everyone knows the two clocks |

### Epoch I — Triage (H0–H1 = Year 0–3,599)
| # | Action | Owner | Exit criteria |
|---|---|---|---|
| 1.1 | Self-host Monaco (`public/monaco/` + `copy-monaco.mjs`), remove CSP block, fix retry button | Kabir + Arjun | No CDN request; no 3.5s spinner; retry works |
| 1.2 | Hide 8 unverified languages behind `Coming Soon`; ship Python + JS only | Dev + Kabir | Dropdown matches execution reality |
| 1.3 | Fix scorecard cache bypass (`interview_routes.py:1035`) | Arjun + Nisha | Cached scorecard served on repeat GET; COGS drops |
| 1.4 | Remove duplicate TTS path (`room/page.tsx:970-973`) | Kabir | No double `/speak` + `/speak/stream`; cache hits |

### Epoch II — Foundation (H1–H4 = Year 3,600–14,399)
| # | Action | Owner | Exit criteria |
|---|---|---|---|
| 2.1 | Profile save: accept `snake_case` **and** `camelCase`; return `phone` on GET (`H15`) | Dev | No "Profile Incomplete" after a complete save |
| 2.2 | Room soft-lock: real LiveKit check + retry; dead-mic recovery banner; fix stale `isThinkingPaused` closure | Kabir + Dev | Candidate can always enter/exit; mic death is visible + recoverable |
| 2.3 | Scorecard math: fix `competencyPillars` array `NaN%` and `0–10` vs `%` scaling | Dev | No NaN; scores display correctly |
| 2.4 | Wallet deep-link: `?pack=` opens the recharge modal | Riya + Dev | Click from `/pricing` lands ready to pay |

### Epoch III — Hardening (H4–H8 = Year 14,400–28,799)
| # | Action | Owner | Exit criteria |
|---|---|---|---|
| 3.1 | Strip `RAZORPAY_KEY_ID` from 503; label Card/NetBanking vs UPI accurately | Nisha + Arjun | No secret names in UI; ledger labels match payment method |
| 3.2 | Reconcile biometric copy (`/`, `room`, `/services`, `/ai-transparency`) | Farah + Riya | One truth: no facial/gaze/emotion analysis, consistently stated |
| 3.3 | Rewrite `deletionNote` honestly; fix super-admin viewer link → `/live`; fail-closed Lever webhook | Arjun + Farah | Copy matches code; webhook rejects unsigned inbound |
| 3.4 | Bound `evaluation_rubrics.find({})` to `org_id`; add missing MongoDB indexes | Arjun | No cross-tenant scans; indexed queries |

### Epoch IV — Velocity (H8–H12 = Year 28,800–43,199)
| # | Action | Owner | Exit criteria |
|---|---|---|---|
| 4.1 | Tune `AUTO_SUBMIT_DELAY_SECONDS`; skip STT when typed/edited; fix `ttsAbortRef` | Kabir + Dev | Perceived latency < 2s; typed answers never wait on STT |
| 4.2 | Pass `voice` prop from room; unhardcode Whisper `language="en"` | Dev | Hinglish round-trip works; cache keys isolate English/Hinglish |
| 4.3 | Add STT timeouts (OpenAI path), pool Groq client, remove temp-file round-trip | Arjun | No 600s hangs; no thread leaks |
| 4.4 | Cloudinary/S3 upload + chunk retry queue; stream without full-body RAM buffer | Kabir + Arjun | Recordings survive device sleep; memory bounded |

### Epoch V — Proof (H12–H18 = Year 43,200–64,799)
| # | Action | Owner | Exit criteria |
|---|---|---|---|
| 5.1 | Full backend `pytest --strict-markers` + frontend `npm test`, `tsc`, `lint`, `build` | Arjun + Kabir | All green; 62/62 static pages |
| 5.2 | Playwright E2E + axe on candidate/recruiter/admin flows | Dev + Riya | 30/30 E2E; Lighthouse a11y ≥ 0.96 |
| 5.3 | Live 2-turn voice + camera/mic + recording 206 playback check | Kabir + Arjun | `window.__progeniAudioTimeline` correct; seek works |
| 5.4 | DPDP purge on disposable candidate + LL144 endpoints return 200 | Farah | Deletion counts correct; audit trail intact |

### Epoch VI — Launch (H18–H22 = Year 64,800–79,199)
| # | Action | Owner | Exit criteria |
|---|---|---|---|
| 6.1 | Funnel polish: Home CTAs `?pack=`, hero tabs interactive, 401 noise suppressed | Riya + Dev | No dead CTAs; console clean |
| 6.2 | `/pricing` recruiter tab fix; `/register` semantics; `llms.txt` H1; copy sweep | Riya + Farah | Consistent, accessible, honest |
| 6.3 | Record 90s founder demo on verified build; configure `/super-admin/packages` | Aarav + Riya | Demo locked; pricing renders live |
| 6.4 | Stage Monday outreach queue (20 B2B + 15 T&P) | Aarav + Riya | Queue ready, not sent |

### Epoch VII — Freeze (H22–H24 = Year 79,200–86,400)
| # | Action | Owner | Exit criteria |
|---|---|---|---|
| 7.1 | Go/No-Go gate: zero P0/P1, all SLAs green, rollback SHA ready | Owner + Meera | Signed sign-off |
| 7.2 | Freeze code & infra; enable overnight alerting; on-call rotation | Arjun + Kabir | Frozen, monitored |
| 7.3 | **GO / NO-GO** on Monday 09:00 outreach | Owner | Decision logged |

---

## 5. The Deep-Time Roadmap (what survives each epoch)

| Simulated horizon | Real equivalent | Strategic bet | What must be true |
|---|---|---|---|
| **Year 0–10** | seconds 0–10 | **Honesty compounding** | Every claim traces to code; no broken languages, no secret leaks |
| **Year 10–100** | seconds 10–100 | **The India wedge** | Hinglish voice + ₹0.50/min + college T&P pilots become the beachhead |
| **Year 100–1,000** | ~1.7–17 min | **Compliance as moat** | DPDP/LL144 audits turn enterprise legal review into a fast-lane |
| **Year 1,000–10,000** | ~17 min–2.8h | **Evidence OS** | 206 playback + keystroke time-travel + dossiers become the category standard |
| **Year 10,000–43,200** | ~2.8h–12h | **Platform** | ATS sync, multi-file workspaces, real WebRTC voice agent |
| **Year 43,200–86,400** | 12h–24h | **Institution** | "Interview integrity" defined by *transparency*, not surveillance |

> **The deep-time test for any feature:** *"If this ships and we never touch it again, does it still earn trust in Year 10,000?"* If no, cut it or label it `Coming Soon`.

---

## 6. Kill List (explicit anti-goals for these 24 hours)

- ❌ Building 8 new language sandboxes — ship **Python + JS** only.
- ❌ True bidirectional WebRTC AI voice agent — **defer**; keep cascaded HTTP + RAM backchannel.
- ❌ Neural lip-sync avatar / keystroke-diff replay engine — **defer**; current snapshots are honest enough.
- ❌ Live Razorpay/UPI real-money testing — **prohibited**; pilot path only.
- ❌ Paid acquisition before COGS is bounded — **hold**.
- ❌ Multi-file coding projects — **`Coming Soon`**.
- ❌ Any compliance claim not backed by a code citation — **delete it**.

---

## 7. Go/No-Go Gate (Year 86,400)

All must be **GREEN**:
1. **CI parity** — backend ≥ 175 passed, frontend ≥ 75 unit + 30 E2E, lint/tsc/build clean.
2. **Truth parity** — dropdown, deck, and docs all say Python + JS; eight languages marked `Coming Soon`.
3. **Commerce** — no secrets in error UI; `?pack=` opens modal; ledger labels accurate.
4. **Voice** — 2-turn real check; typed answers skip STT; Hinglish cache isolated.
5. **Security** — cross-tenant `403`; webhook fail-closed; `deletionNote` honest.
6. **Compliance** — disposable DPDP purge verified; LL144 endpoints 200.
7. **Launch** — demo recorded; packages configured; outreach staged, not sent.

**Owner's final word (Year 86,400):**
> "We did not win 86,400 years by being the fastest. We won by being the *truest* — and then being fast on top of true. Monday, we knock on doors with a product that cannot be embarrassed. That is the whole plan."

---

*Filed by the Owner. Both CEOs and all six team members are bound to this resolution. Revisions require the Owner's clock.*
