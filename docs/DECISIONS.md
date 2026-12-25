# Panna (पन्ना) — Decisions Log

## 2026-12-25 — Local Dev First
- **Decision**: Build for local development first (Vite proxy -> FastAPI); defer hosting selection until closer to 27 Dec 2026.
- **Why**: Keeps focus on core product quality while leaving the URL layout (`/api/*`, `/ws/*`) ready for single-container deployment later.

## 2026-12-25 — Browser `localStorage` Persistence (Zero Server DB, Zero Audio)
- **Decision**: Store chapters, transcripts, story maps, explanation language, and reader name corrections in browser memory + `localStorage`. Never store audio anywhere and add no server database.
- **Why**: Preserves text across refreshes and network drops while keeping strict privacy and zero-login simplicity.

## 2026-12-25 — Personal Book Index (Chapters)
- **Decision**: Inside the closed cover sits a printed Table of Contents listing only the reader's own read-aloud sessions as chapters (from `localStorage`). Reopening a chapter triggers a short spoken "Previously…" recap and continues its map.
- **Why**: Gives readers continuity across stories/chapters without introducing login, a pre-loaded book library, or external spoilers.

## 2026-12-25 — On-Demand Oral Q&A With Evidence Highlighting (No Forced Quiz)
- **Decision**: Closing a chapter no longer forces 3 recall questions. Whenever the reader asks for Q&A by voice, Prism routes to Q&A; if the count is unspecified, Panna asks aloud how many questions they want; `sarvam-105b` generates questions from read text only and asks them one by one. Wrong answers flip back to the printed page, highlight the exact evidence sentence, and explain aloud where the user went wrong.
- **Why**: Removes friction at close time and turns Q&A into an active, grounded comprehension check backed by textual evidence.

## 2026-12-25 — Lift Hard 8-Character Cap on Story Map
- **Decision**: Replace "max 8 characters visible at once" with "simply add every discovered character to the diagram", gently shrinking/spreading nodes so the map stays readable without deleting people or jumping.
- **Why**: Explicit user override of the earlier invariant; keeps the full cast visible as stories grow.

## 2026-12-25 — Voice-Only Return From Story Map
- **Decision**: After displaying and speaking the story map, stay on the story map until the reader asks via voice to return to reading.
- **Why**: Avoids surprising auto-dismissals and stays faithful to zero-button, voice-first reading.

## 2026-12-25 — Warm Literary Book Aesthetic
- **Decision**: Cream cotton paper (`#FAF5EB`), iron-gall ink (`#1E1A16`), muted vermilion accent (`#B54230`), Literata + Noto Serif Indic fonts, hand-drawn organic SVG ink circles and lines.
- **Why**: Matches the printed-page metaphor and supports clean rendering across all 11 scripts.

## 2026-12-25 — Real Sarvam APIs + Explicit `DEV_MOCK=true` Adapter
- **Decision**: Implement real integrations for `saaras:v4`, `sarvam-prism`, `sarvam-105b`, and `bulbul:v4-flash`, reading `SARVAM_API_KEY` from backend `.env`, plus an explicit mock/replay adapter restricted to `DEV_MOCK=true` and automated tests.
- **Why**: Keeps automated tests fast, deterministic, and free while preventing silent fake fallbacks in normal operation.

## 2026-12-25 — Defer Word Meanings & Pretext Name-Lifting
- **Decision**: Keep word meanings on request and Pretext name-lifting in the deferred backlog until core reading, personal chapter index, story map, 11 languages, and Q&A evidence highlighting are verified.
- **Why**: Protects the tight 29 Dec hackathon timeline and ensures the core experience is rock-solid first.

## 2026-12-25 — Sarvam API Verified Details
- **Decision**: Use `od-IN` for Odia (not `or-IN`), `criteria` + `instructions` for `sarvam-prism` `choice` questions at `POST /v2/systemone`, and handshake query-param `keyterms` (max 50 terms, <= 64 chars) with reconnect sync for `saaras:v4`.
- **Why**: Verified directly against `docs.sarvam.ai` to prevent runtime `422` and WS mismatch errors.

## 2026-12-25 — Rules Source (`AGENTS.md` Absent)
- **Decision**: Use `docs/RULES.md` as the authoritative rules and invariants source because `AGENTS.md` is not present in the workspace.
- **Why**: Keeps every contributor aligned on security, privacy, zero-button UI, language, and testing rules without duplicating a missing file.

## 2026-12-25 — Phase 1 Flat Module Layout & Scope
- **Decision**: Build Phase 1 ONLY right now — live speech-to-text streaming from a closed book cover onto a printed page — with a flat module layout:
  - Backend: `backend/main.py`, `backend/sarvam_client.py`, `backend/schemas.py`, `backend/requirements.txt`, `backend/.env.example`, `backend/smoke_test.py` (instead of a nested `backend/app/services/` package).
  - Backend endpoints: `GET /api/health` returning `{status, has_api_key, sarvam_stt_model, phase}` and `WS /ws/stt` (instead of `/ws/listen`) streaming `{type: "partial" | "final", text, pause_ms, timestamp}` plus `status`/`error` events.
  - Frontend: `src/components/BookCover.tsx`, `src/components/PrintedPage.tsx`, `src/components/InkDot.tsx`, `src/hooks/useAudioStream.ts`, `src/hooks/usePannaMachine.ts` (instead of separate `src/audio/` and `src/state/` folders).
  - No intent classification, story maps, chapter index, Q&A, TTS playback, or silent mock fallback (`DEV_MOCK` deferred to Phase 2+); missing `SARVAM_API_KEY` emits an explicit `error` (`code: "missing_api_key"`) / `status` JSON event and closes cleanly.
- **Why**: Keeps the initial vertical slice small, readable, and easy to verify end-to-end before adding Phase 2+ modules.

## 2026-12-25 — Phase 2 Scope: Intent Router, Incremental Story Engine & 8-Active Character Limit
- **Decision**: For Phase 2 (no SVG story map UI and no TTS playback yet), extend the flat backend layout with `backend/story_engine.py` and `backend/eval_prism.py`:
  - `POST /api/intent` calls `sarvam-prism` (`POST /v2/systemone`) with exactly 8 allowed intents (`story`, `explain`, `change_language`, `who_is`, `fix_name`, `pause`, `resume`, `close`), 11 supported languages (`od-IN` for Odia) + `unsupported`, optional character choice, and `INTENT_CONFIDENCE_THRESHOLD=0.7` fallback to `story`.
  - Per-session in-memory backend state tracks `read_paragraphs`, `story_graph`, `explanation_language` (default `hi-IN`), and `locked_name_overrides`.
  - **Character cap reconciliation**: API `story_graph.characters` returns **max 8 active** characters per the explicit Phase 2 spec while preserving archived character IDs internally so returning characters merge cleanly without losing IDs or locked name overrides.
  - `POST /api/story/fix-name` extracts `{old_name, corrected_name}` via `sarvam-105b`, applies immediately, locks the override, and pushes updated `keyterms` to any active `/ws/stt` proxy matching `session_id` (and returns `keyterms` to the frontend).
  - Frontend adds optimistic display + fade/collapse for non-`story` intents, `pause`/`resume`, and temporary `console.debug` logging with zero visible debug UI.
- **Why**: Follows the explicit Phase 2 spec while keeping older character IDs intact and keeping the reading page strictly chrome-free.

## 2026-12-25 — Phase 3 Scope: SVG Story Map, 11-Language Redraw, Spacebar/Sleep & Single-Container Deploy
- **Decision**: Execute Phase 3 ONLY (no TTS playback and no close-book recall yet):
  - Deterministic custom SVG story map (`frontend/src/lib/mapLayout.ts` + `frontend/src/components/StoryMap.tsx`) with up to 8 active character circles, `?` uncertain markers, collision-free 1–3 word curved edge labels, margin chronological events, 3-line bottom summary, and `"Who is this?"` spotlight focus mode.
  - **Odia code invariant kept canonical**: Verified directly in `sarvamai==0.1.52` (`TextToSpeechLanguage` literal) that Sarvam requires `od-IN` (not `or-IN`). The backend stores and sends `od-IN` canonically and returns a polite unsupported response for unknown/unsupported codes without mutating `explanation_language`.
  - `POST /api/story/language` translates/redraws existing story-map labels, events, bios, and summary into the new language's everyday spoken style and native script while preserving exact character IDs and `(from, to)` edges.
  - Hidden `Spacebar` shortcut triggers `explain` for noisy live demos; 2-minute silence auto-sleep dims the page, pauses `/ws/stt` streaming, and wakes on a single page tap.
  - Single-container deploy files (`Dockerfile`, `.dockerignore`, `render.yaml`) + FastAPI static serving of `frontend/dist` with `/api/*` and `/ws/*` precedence and `wss://` behind HTTPS proxies.
- **Why**: Delivers the complete visual, multilingual, and deployable story-map experience before adding Phase 4 voice/TTS and recall.

## 2026-12-25 — Phase 4 Scope: Bulbul TTS, Half-Duplex Gate & Close-Book 3-Question Recall
- **Decision**: Execute Phase 4:
  - Add `POST /api/tts` using `bulbul:v4-flash` with verified per-language narration speakers from `sarvamai==0.1.52` (`od-IN` for Odia, in-memory WAV bytes, zero disk writes).
  - Add strict half-duplex mic gating while `SPEAKING` (outgoing PCM frames dropped + late transcripts ignored) and instant tap-to-interrupt stopping playback, clearing the audio buffer, and returning cleanly to `READING` with mic active.
  - **Close-book flow updated per Phase 4 spec**: On `close`, transition to `CONFIRM_CLOSE` and ask aloud before closing; declining returns to `READING` with zero state loss; confirming transitions to `RECALL`, generates 3 short spoiler-free recall questions strictly from `read_paragraphs`, speaks each question → listens → gives warm 1-sentence feedback, then closes back to `BookCover`. (Supersedes the earlier "no forced recall on close" note in this phase.)
  - Resilience: `call_sarvam_105b_json` retries once on HTTP/network errors as well as invalid JSON; `story_engine.explain` and `change_language` return the previous valid `story_graph` cleanly with `recovered_from_error=True` if both attempts fail (while still returning explicit `503 missing_api_key` when no key is configured).
- **Why**: Matches the explicit Phase 4 user spec and protects live reading sessions from echo feedback, accidental closes, and transient API errors.
