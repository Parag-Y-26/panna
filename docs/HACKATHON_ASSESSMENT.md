# Panna (पन्ना) — Feature Inventory, Hackathon Expectations & Assessment

> Date: 2026-12-25 (Day 1 of 5) · Track: **Resolution 01 — Read More Books** · Repo: https://github.com/Parag-Y-26/panna

---

## 1. Feature Inventory

### Built in Code (Verified Offline)
- **Zero-button physical book UI:** Closed linen cover (`पन्ना / Panna`) → single tap unlocks audio/mic → single cream-paper reading page (`#FAF5EB`) with `Literata` + 9 `Noto Serif` Indic fonts, zero buttons/menus/sidebars, and one small vermilion ink dot showing state (`listening`, `thinking`, `speaking`, `paused`, `reconnecting`, `sleeping`).
- **Live speech-to-text streaming:** `AudioWorklet` (+ `ScriptProcessorNode` fallback) captures 16 kHz mono PCM16 in RAM → FastAPI `WS /ws/stt` → Sarvam `saaras:v4` (`language_code=auto`, `mode=codemix`, dynamic `keyterms` reconnect on new/corrected names, `pause_ms` paragraph grouping).
- **Zero-button voice intent routing:** `sarvam-prism` (`POST /v2/systemone`) classifies every finalized sentence into 11 semantic intents (`story`, `explain`, `change_language`, `who_is`, `fix_name`, `define_word`, `create_page`, `go_to_index`, `pause`, `resume`, `close`) using speech-act criteria with no fixed trigger words, `0.7` confidence fallback to `story`, detected-language + recent-context state, and a 74-case semantic + adversarial eval suite (`backend/eval_prism.py`).
- **Optimistic printing & fade-off:** Spoken sentences appear immediately; non-`story` commands smoothly fade and collapse off the page; `pause`/`resume` dims the ink dot and stops appending lines.
- **Incremental, spoiler-free story engine:** `sarvam-105b` strict JSON updates (`POST /api/story/explain`), merges aliases/pronouns without duplicating character IDs, flags uncertain people with `?`, caps relationship labels at 1–3 words, caps summary at 3 lines, and caps active cast at 8 (archiving older IDs up to 64 total).
- **Custom SVG Story Map:** Deterministic collision-free layout (`frontend/src/lib/mapLayout.ts`, `frontend/src/components/StoryMap.tsx`) verified to **0 overlaps / 0 clipping** across 1, 3, 5, and 8 characters + 15 dense edges on desktop (`900×560`) and mobile (`440×640`), with hand-drawn ink circles, curved connectors, margin events, bottom 3-line summary, and page↔map ink morph.
- **`"Who is this?"` spotlight mode:** Dims unrelated nodes/edges, highlights the queried character + direct links in vermilion, shows its bio, and speaks the explanation.
- **Reader name corrections always win:** `POST /api/story/fix-name` locks overrides permanently across canonical names, aliases, bios, events, and summaries, and pushes updated `keyterms` straight to the active `/ws/stt` session.
- **10 Indian languages + English:** Hindi (default), Bengali, Gujarati, Kannada, Malayalam, Marathi, Odia (`od-IN`), Punjabi, Tamil, Telugu, and English. `change_language` redraws existing map labels/bios/events/summary in everyday spoken native script keeping exact IDs/edges; unsupported languages return a polite spoken notice without mutating state; story dialogue never changes the language.
- **Spoken voice output & half-duplex audio:** `bulbul:v4-flash` (`POST /api/tts`) with verified narration personas per language, in-memory WAV chunking, strict mic gating while `SPEAKING` (no self-transcription echo), and tap-anywhere interrupt returning cleanly to `READING`.
- **Close-book confirmation + 3-question recall:** `close` asks aloud first (`CONFIRM_CLOSE`); declining returns to reading with zero loss; confirming runs 3 spoiler-free recall questions aloud with warm 1-sentence feedback, then closes back to the cover.
- **Demo & credit guards:** Hidden `Spacebar` shortcut triggers `explain`; 2-minute silence auto-sleeps/dims the page and wakes on a single tap.
- **Failure resilience & security hardening:**
  - `sarvam-105b` retries once on `429`/`5xx`/network/bad JSON and keeps the old map intact on repeated failure.
  - WebSocket reconnects with exponential backoff (`1s → 2s → 4s → 8s → 10s`) keeping lines and map intact.
  - Bounded LRU/TTL sessions (`MAX_SESSIONS = 500`, `SESSION_TTL_SECONDS = 3600`), transcript/event/character caps (`200` paragraphs, `64,000` chars, `200` events, `64` chars, HTTP `413`), and regex backslash replacement fix (`\1`, `\g<0>`).
  - Strict `session_id` isolation (`^[A-Za-z0-9_-]{16,128}$`), no `"default"` fallback, `X-Panna-Session-Id` header on `GET /api/story/state`, validated `init` first frame (5s timeout) on `WS /ws/stt`, CSPRNG fallback IDs (`crypto.getRandomValues`).
  - Bounded in-process rate limits (HTTP `429` + `Retry-After`), WS `Origin` validation, concurrent WS caps (`3`/IP, `20` global), `8 KB` text frame cap, `update_keyterms` 2s cooldown, `3600s` max WS lifetime.
  - Restricted `--forwarded-allow-ips` in `Dockerfile`, HTTP security headers + CSP (`0` console errors verified against FastAPI-served SPA), `ENV=production` same-origin CORS default, and exact pinned Python dependencies (`backend/requirements.txt`).
- **Deployment & submission setup:** Multi-stage `Dockerfile`, `.dockerignore`, `render.yaml`, submission `README.md`, and `/docs/*`.

### Pending / Not Verified Live Yet
- **Live Sarvam API verification:** `backend/.env` / `SARVAM_API_KEY` is not yet configured in the local environment, so all 5 live checks in `backend/test_acceptance.py` (real STT, Prism `>= 65/74`, `105B` JSON quality, and Bulbul audio across 11 languages) remain `PENDING`.
- **Deployment & submission assets:** `docker build` has not run yet (Docker not installed locally), no live deployed URL yet, no demo video yet, and no feedback form yet.
- **Deferred / unbuilt ideas from `/grill-me`:** Personal `localStorage` chapter Book Index / `"Previously…"` recap, on-demand Q&A with evidence-line highlighting on wrong answers, word meanings on request, and Pretext typographic name-lifting.

---

## 2. Sarvam Year-End Hackathon 2026 Expectations

From `sarvam.ai` and `Panna features and rules.md`:
- **Event window:** 5-day online build (**Dec 25 – Dec 30, 2026**; final full build day Dec 29). Solo or team of up to 4.
- **Track — Resolution 01 ("Read More Books"):** *"Build something that helps people read more and remember it."*
- **Scoring split:**
  - **90% — Judges' Review:** Full review of every submission (product utility, depth of Sarvam AI stack integration, craft/execution).
  - **10% — Leaderboard:**

| Item | Points | Plan |
| --- | :---: | --- |
| Shipped | 50 | Deploy by 27 Dec |
| 4 Sarvam products | 35 | `saaras:v4`, `sarvam-prism`, `sarvam-105b`, `bulbul:v4-flash` (assumes Prism counts) |
| Commits on all 5 days | 40 | First commits on 25 Dec; keep committing Dec 26–29 |
| 10 Indian languages | 20 | All 10 + English built (test all 11 live) |
| Live link | 10 | Render deployment via `render.yaml` |
| Demo video | 10 | Record 29 Dec (90–120s) |
| README | 5 | Done in `README.md` (add live & video links) |
| Feedback form | 10 | Submit 29 Dec |
| Posts | 40 (max 100) | 2 updates/day |
| Project score | up to 50 | From judges' review |

---

## 3. Rating of Idea & Current Execution (25 Dec 2026)

| Dimension | Score | Verdict |
| --- | :---: | --- |
| **Idea & Track Fit** | **9.5 / 10** | Standout fit for *"read more and remember it."* Zero-button printed-book metaphor, no-spoilers rule, codemix reading + native-script explanation, and voice-only close recall stand out from generic PDF chat wrappers. |
| **Sarvam Stack Depth** | **9.0 / 10** | Uses **4 distinct Sarvam models** for what each is best at (`saaras:v4`, `sarvam-prism`, `sarvam-105b`, `bulbul:v4-flash`). Zero gimmicks. |
| **Code Craft & Architecture** | **9.0 / 10** | Clean separation, zero heavy graph libraries, collision-free Indic-aware SVG layout (`0` overlaps across 8 chars/15 edges), deterministic tests, verified `od-IN` SDK code, clean CSP/zero-console-error SPA build. |
| **Security & Reliability** | **9.5 / 10** | Zero audio stored, strict key isolation, LRU/TTL session bounds, HTTP `413`/`429`, WS `Origin` + `init` frame + caps, regex fix, retry-once preserving old map, CSP headers, same-origin prod CORS, pinned requirements. |
| **Live Readiness (Right Now)** | **4.5 / 10** | **Biggest gap.** Nothing has been verified against a live `SARVAM_API_KEY` yet — real mic latency, Prism false-close accuracy on spoken Marathi/Hinglish, `105B` JSON adherence across all 11 scripts, and Bulbul prosody/echo gating remain untested. No live link or demo video yet. |
| **Feature Scope vs. Original Vision** | **7.5 / 10** | All 5 phased build tasks are complete, plus `Spacebar` demo shortcut and 2-min auto-sleep. Missing `/grill-me` extras (personal `localStorage` chapter index + evidence-line highlighting on wrong Q&A answers) would further elevate the *"remember it"* hook. |

### Overall Scores
- **Right now (Day 1, Dec 25):** **7.4 / 10** *(~9.3/10 engineering & concept, honestly pulled down until live-tested and deployed).*
- **Projected after live testing + Prism tuning + Render deploy + crisp demo video:** **9.0 – 9.3 / 10**.

---

## 4. Top 3 High-ROI Next Steps (Before Dec 29)
1. **Configure `backend/.env` with `SARVAM_API_KEY` and test live immediately:** run `smoke_test.py` → `eval_prism.py` → real mic/speakers with English, Hindi, and Marathi. Tune prompts/threshold from real failures before adding any new features.
2. **Deploy to Render early (target Dec 27):** verify real HTTPS `wss://` mic streaming, configure `FORWARDED_ALLOW_IPS`, confirm `/api/health`, and bank the shipped/live-link points.
3. **Commit daily (Dec 25–29) + post 2 updates/day + record a tight 90–120s demo video** showcasing: quoted dialogue ignored → `"Wait, what just happened?"` map morph → `"Tamil mein batao"` redraw → `"Ravi nahi Raavi"` fix → close-book 3-question recall. *(Add evidence-line highlighting / `localStorage` chapter index only after live testing is rock-solid.)*
