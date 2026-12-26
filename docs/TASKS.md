# Panna (पन्ना) — Tasks

Legend: `[ ]` todo · `[~]` in progress · `[x]` done · `[!]` blocked

## Phase 0: Discovery & Docs
- [x] Inspect existing workspace (`Panna features and rules.md`) and verify Sarvam API schemas
- [x] Complete `/grill-me` design interview covering architecture, storage, Q&A, index, cap, aesthetics, voice nav, mocks, and scope
- [x] Create `/docs` specification suite (`DESIGN.md`, `ARCHITECTURE.md`, `SYSTEM_DESIGN.md`, `RULES.md`, `WORKFLOW.md`, `TASKS.md`, `DECISIONS.md`)

## Phase 1: Live Book-to-Speech Streaming Slice (Verified Offline — Live Key Check Pending)
> Scope: Phase 1 ONLY. No intent classification, story maps, chapter index, Q&A, or TTS playback yet.

- [x] Initialize root `.gitignore` (protect `.env`, `.env.*` keeping `!.env.example`, `__pycache__/`, `*.py[cod]`, `.venv/`, `venv/`, `node_modules/`, `dist/`, `.pytest_cache/`, `*.wav`, `*.mp3`, `*.pcm`, `*.ogg`, `*.webm`)
- [x] Create `backend/requirements.txt` and `backend/.env.example` (`SARVAM_API_KEY`, `SARVAM_STT_MODEL=saaras:v4`, `CORS_ORIGINS`, `SLEEP_TIMEOUT_SECONDS=120`)
- [x] Build `backend/schemas.py` (`HealthResponse`, `TranscriptEvent`, `StatusEvent`, `ErrorEvent`, `KeytermsControl`)
- [x] Build `backend/sarvam_client.py` (`SaarasRealtimeProxy` for `saaras:v4` WS with `language_code=auto`, `mode=codemix`, `keyterms` reconnect, `pause_ms`, explicit `missing_api_key` error, plus endpoint constants/checkers for smoke test)
- [x] Build `backend/main.py` (local dev CORS, `GET /api/health` returning `{status, has_api_key, sarvam_stt_model, phase}`, `WS /ws/stt`)
- [x] Build `backend/smoke_test.py` (CLI connectivity check for `saaras:v4`, `sarvam-prism` `/v2/systemone`, `sarvam-105b`, `bulbul:v4-flash` with `od-IN` awareness; no secret printing)
- [x] Scaffold `frontend/` (Vite + React + TS `strict: true`, `vite.config.ts` proxy for `/api` & `/ws` -> `127.0.0.1:8000` with `ws: true`, `index.html` with `Literata` + Noto Serif Indic fonts, `src/vite-env.d.ts`, `src/types/panna.ts` Phase 1 types, `src/styles/tokens.css`, `src/styles/book.css`)
- [x] Build `frontend/src/components/BookCover.tsx` (closed `"Panna"` / `"पन्ना"` cover, mic off until tapped, unlocks `AudioContext` + mic)
- [x] Build `frontend/src/hooks/useAudioStream.ts` (`AudioWorklet` + `ScriptProcessorNode` fallback, 16 kHz mono PCM16 over `WS /ws/stt`, 120s sleep, exponential backoff reconnect, `updateKeyterms`, zero persistence)
- [x] Build `frontend/src/hooks/usePannaMachine.ts` (`view`, `dotState`, `finalLines`, `partialText`, `connectionNotice`)
- [x] Build `frontend/src/components/PrintedPage.tsx` (zero buttons/menus/toolbars/sidebars/split-screen, 4 soft preface phrases before speech, live wet/dry ink, tap-to-wake when sleeping) and `frontend/src/components/InkDot.tsx`
- [x] Align `docs/ARCHITECTURE.md`, `docs/SYSTEM_DESIGN.md`, `docs/TASKS.md`, and `docs/DECISIONS.md` with Phase 1 flat layout and `/ws/stt` contract
- [x] Pass `@verifier` checks (`py_compile` + `main:app` import/health check, `npx tsc --noEmit` + `npm run build`, hard invariants, `.gitignore`, docs alignment)
- [ ] Manual live check: English + Marathi realtime speech streaming once `SARVAM_API_KEY` is added to `backend/.env`

## Phase 2: Intent Routing, Fade-Off UX & Incremental Story Engine (Verified Offline — Live Key Check Pending)
> Scope: Phase 2 ONLY. No SVG story map UI or TTS playback yet.

- [x] Extend `backend/schemas.py` with Phase 2 intent (`8` strict options, `11` languages + `unsupported`) and story-graph models (`max 8 active`, `from`/`to`/`label`, `summary_lines` max 3)
- [x] Add `classify_intent` (`sarvam-prism`, threshold `0.7`) and `call_sarvam_105b_json` (strict JSON schema + retry-once, no-spoiler prompts) in `backend/sarvam_client.py`
- [x] Build `backend/story_engine.py` (per-session in-memory state, incremental merge, locked reader name overrides, max 8 active characters, 1–3 word labels, max 3 summary lines, keyterms extraction)
- [x] Wire `POST /api/intent`, `POST /api/story/paragraph`, `POST /api/story/language`, `POST /api/story/explain`, `POST /api/story/who-is`, `POST /api/story/fix-name`, and `GET /api/story/state` in `backend/main.py` plus active `/ws/stt` `keyterms` push by `session_id`
- [x] Build 74-case automated intent evaluation suite (`backend/eval_prism.py`) with English, Hindi, Marathi, Hinglish, Romanized code-mixing, semantic paraphrases, and 16 adversarial story dialogue cases (target >= 65/74, 0 false closes)
- [x] Wire optimistic rendering, fade/collapse for non-`story` intents, `pause`/`resume` (hollow muted ink dot), and temporary `console.debug` logging in `usePannaMachine.ts` and `PrintedPage.tsx` (zero visible debug UI)
- [x] Offline verification passed: `py_compile`, `eval_prism.py` dry-run (40/40 schema/threshold checks), 3-paragraph incremental merge & lock invariants, FastAPI route/validation checks (`od-IN` accepted, `or-IN` rejected), `tsc --noEmit`, `npm run build`, and frontend invariant grep
- [ ] Live Sarvam check: run `backend/eval_prism.py` (target >= 65/74, 0 false closes) and live 3-paragraph `sarvam-105b` test once `SARVAM_API_KEY` is added to `backend/.env`

## Phase 3: SVG Story Map, 11-Language Redraw, Demo Controls & Production Deploy (Verified Offline — Live Key & Docker Pending)
> Scope: Phase 3 ONLY. No TTS playback or close-book recall yet.

- [x] Build deterministic collision-free layout engine (`frontend/src/lib/mapLayout.ts`) for 1–8 characters, curved ink edges, non-overlapping 1–3 word labels, and crossing reduction
- [x] Build custom SVG `frontend/src/components/StoryMap.tsx` (circles + `?`, edge labels, margin events, 3-line summary, `"Who is this?"` spotlight mode, subtle page↔map ink morph)
- [x] Upgrade `backend/story_engine.py` and `POST /api/story/language` for all 11 languages (`od-IN` canonically for Odia — verified in `sarvamai==0.1.52`), redrawing existing story map while preserving exact IDs/edges, and returning polite unsupported message without mutating session language
- [x] Add hidden `Spacebar` explain shortcut and dimmed 2-minute silence auto-sleep / single-tap wake polish in `usePannaMachine.ts`, `App.tsx`, and `book.css`
- [x] Configure FastAPI `backend/main.py` to serve built `frontend/dist` static files while preserving `/api/*` and `/ws/*` routes; add multi-stage `Dockerfile`, `.dockerignore`, and `render.yaml`
- [x] Offline verification passed: `mapLayout.ts` (`TOTAL_ISSUES=0` across 1, 3, 5, 8 chars + 15 dense edges on desktop `900×560` and mobile `440×640`), Hindi → Tamil → Marathi ID/edge preservation, unsupported `fr-FR`/`or-IN` refusal, FastAPI serving `frontend/dist`, `py_compile`, `tsc --noEmit`, `npm run build`, and zero-button/zero-secret/zero-audio-storage audit
- [ ] Run `docker build` once Docker is available on a build host, and test live `sarvam-105b` redraw across all 11 languages once `SARVAM_API_KEY` is added to `backend/.env`

## Phase 4: Bulbul TTS, Half-Duplex Audio Gate, Close-Book Recall & Resilience (Verified Offline — Live Key Pending)
- [x] Integrate `bulbul:v4-flash` (`synthesize_speech`) with verified per-language narration speakers and `POST /api/tts` (in-memory WAV bytes, chunking > 2400 chars, zero disk writes)
- [x] Harden `call_sarvam_105b_json` retry-once (network/HTTP 429/5xx/JSON) and return previous valid `story_graph` cleanly (`recovered_from_error`) on repeated failure in `story_engine.py`
- [x] Add `CONFIRM_CLOSE` yes/no classifier (`POST /api/intent/confirm-close`) and 3-question spoiler-free `RECALL` engine (`POST /api/story/recall/start`, `POST /api/story/recall/feedback`, `POST /api/story/reset`)
- [x] Add strict half-duplex mic gating during `SPEAKING`, in-memory Web Audio TTS player, and instant tap-to-interrupt (cleans up buffer, returns to `READING` with mic active) in `useAudioStream.ts` and `usePannaMachine.ts`
- [x] Wire `CONFIRM_CLOSE` -> `RECALL` (3 Q&As aloud) -> `BookCover` and preserve printed lines + story map across `/ws/stt` disconnect/reconnect with subtle reconnecting ink dot
- [x] Offline verification passed: all 11 Bulbul speakers verified in `sarvamai==0.1.52`, exact 1-retry LLM failure + old-map preservation test, in-memory WAV chunking/concat test, 3-question recall + language-preserving reset, half-duplex/interrupt/WS-drop audit, `py_compile`, `tsc --noEmit`, and `npm run build`
- [ ] Live end-to-end audio check: confirm Bulbul TTS playback, echo gate, tap-to-interrupt, and 3-question recall aloud in browser once `SARVAM_API_KEY` is added to `backend/.env`

## Phase 5: Automated Acceptance Suite, Hardening & Submission Docs (Offline Complete — Live Key Pending)
> Note: Live Sarvam checks (`smoke_test.py`, `eval_prism.py`, `test_acceptance.py` live rows) await the user creating `backend/.env` with `SARVAM_API_KEY`. See `docs/HACKATHON_ASSESSMENT.md` for full feature inventory, competition expectations, and Day 1 execution rating.

- [x] Build automated acceptance suite (`backend/test_acceptance.py`) covering every "Done when" criterion with honest `PASS` / `FAIL` / `PENDING` table (zero fake live passes)
- [x] Write submission-ready `README.md` (pitch, link placeholders, architecture, Sarvam stack table, setup commands, supported languages including `od-IN` note)
- [x] Security hardening F-02 (`backend/story_engine.py`, `backend/main.py`): bounded LRU/TTL sessions (`500`, `1h`), `peek_session()`, paragraph/char/event/char caps (HTTP `413`), and regex backslash override fix
- [x] Security hardening F-01 / P-01 (`Dockerfile`, `render.yaml`, `backend/.env.example`, `backend/sarvam_client.py`, `backend/main.py`): restricted `--forwarded-allow-ips`, `_get_client_ip()`, bounded HTTP `429` rate limits, WS `Origin` check, concurrent WS caps, `8 KB` text cap, `update_keyterms` cooldown, and `3600s` max WS lifetime
- [x] Security hardening F-03 (`backend/schemas.py`, `backend/main.py`, `frontend/src/types/panna.ts`, `frontend/src/hooks/useAudioStream.ts`, `frontend/src/hooks/usePannaMachine.ts`): strict `^[A-Za-z0-9_-]{16,128}$` `session_id` (zero `"default"`), `X-Panna-Session-Id` header on `/api/story/state`, WS `init` control frame (5s timeout, PCM gated until sent), and `crypto.getRandomValues` fallback
- [x] Defense-in-depth hardening (`backend/main.py`, `backend/sarvam_client.py`, `backend/requirements.txt`, `render.yaml`): HTTP security headers + CSP (verified 0 console errors in browser), `ENV=production` same-origin CORS default, and exact pinned Python versions (`test_acceptance.py` `13 PASS | 0 FAIL | 5 PENDING`)
- [x] Push repo and hardening updates to GitHub (`https://github.com/Parag-Y-26/panna`, commits `c27c3ab` and `af549f9`)
- [x] Record Day 1 feature inventory, hackathon expectations, honest ratings, and Top 3 next steps in `docs/HACKATHON_ASSESSMENT.md`
- [x] Remediation Phase 1 (uncommitted — CR-01, CR-11, CR-02): upgraded `vite` to `6.4.6`, switched `Dockerfile` to `exec uvicorn` with `USER panna` and configured Render `FORWARDED_ALLOW_IPS`, fixed `change_language`/`fix_name`/`who_is` unknown-session allocation, added HTTP `429` limits on `GET /api/story/state`, `POST /api/story/reset`, global paragraph cap (`600`), and per-IP new-session creation cap (`5`/min)
- [x] Remediation Phase 2 (uncommitted — CR-05, CR-06): serialized finalized utterances and `Spacebar` explain via `routeQueueRef` + `sessionGenRef` + `turnInFlightRef` + `appStateRef`/`storyHistoryRef` in `usePannaMachine.ts`; added per-session `asyncio.Lock` and rollback-safe commit in `StoryEngine`; made backend single authority for live keyterms push with `syncLocalKeyterms` in `useAudioStream.ts`; serialized `SaarasRealtimeProxy.update_keyterms` under `_connect_lock`/`_lock` with awaited reader-task cancellation (`test_acceptance.py` `15 PASS | 0 FAIL | 5 PENDING`)
- [x] Remediation Phase 3 (uncommitted — CR-08, CR-09, CR-07): `WeakSet<AudioContext>` worklet registration guard, `playbackTokenRef` ghost-audio cancel, terminal WS close-code stop, `64 KB` backpressure drop, mic-error dot safety, 11-lang recall fallback parity (`od-IN`), non-question recall-start fallback, typed `ApiError` & whisper error surfacing (`test_acceptance.py` `16 PASS | 0 FAIL | 5 PENDING`)
- [ ] Run live `smoke_test.py`, `eval_prism.py` (`>= 65/74`, `0` false closes), and `test_acceptance.py` with real `SARVAM_API_KEY` in `backend/.env`
- [ ] Complete manual browser checks before recording demo video (mic + speakers, English/Hindi/Marathi reading, tap-to-interrupt, sleep/wake, close-book recall)
- [ ] Stretch features (word meanings on request, `localStorage` chapter index / `"Previously…"` recap, evidence-line highlight, typographic character-name lift) — held pending user confirmation after live checks pass

## Phase 6: Future / Hackathon Readiness
- [ ] Run `docker build` on a Docker-enabled host, deploy via `render.yaml` (target Dec 27), set `FORWARDED_ALLOW_IPS`, and fill live URL in `README.md`
- [ ] Commit daily (Dec 25–29), post 2 updates/day, record 90–120s demo video, and submit feedback form
