# Panna (पन्ना) — Decisions Log

## 2026-12-25 — Local Dev First
- **Decision**: Build for local development first (Vite proxy -> FastAPI); defer hosting selection until closer to 27 Dec 2026.
- **Why**: Keeps focus on core product quality while leaving the URL layout (`/api/*`, `/ws/*`) ready for single-container deployment later.

## 2026-12-25 — Text-Only `localStorage` Persistence + `/api/story/restore` (Supersedes "No Browser Storage")
- **Decision**: Persist **text-only** chapter state (`finalLines` with `status === 'story'`, `storyGraph`, `lockedNameOverrides`, `explanationLanguage`) in `localStorage` under the versioned key `panna_chapter_v1` (`frontend/src/lib/chapterStorage.ts`). On reopen, `POST /api/story/restore` rehydrates the backend `StoryEngine` session (bounded by the 200-paragraph / 64,000-char caps and rate limits) and Panna speaks a brief spoiler-free "Previously…" recap. Closing the book clears the saved state. **Strict zero-audio-storage invariant preserved**: never store audio buffers, PCM frames, or blobs in `localStorage` or on disk; no `sessionStorage`/`IndexedDB`; no server database.
- **Why**: Preserves reading continuity across tab reloads and backend restarts/spin-downs while keeping strict privacy and zero-login simplicity. Supersedes the earlier "no browser storage at all" note.

## 2026-12-25 — Close-Book Flow: Confirm Then 3-Question Recall (Supersedes On-Demand Q&A)
- **Decision**: On `close`, Panna asks aloud to confirm (`CONFIRM_CLOSE`); declining returns to reading with zero state loss. Confirming enters `RECALL`: `sarvam-105b` generates **3 short spoiler-free recall questions** strictly from `read_paragraphs`, Panna speaks each question, listens to the answer, gives warm 1-sentence feedback, then closes back to the cover. This supersedes the earlier "no forced quiz on close / on-demand Q&A" proposal.
- **Why**: Matches the shipped Phase 4 implementation and protects against accidental closes while grounding recall strictly in read text.

## 2026-12-25 — Story Map Displays Max 8 Active Characters (Supersedes "Lift Cap")
- **Decision**: Keep the **8-active-character cap** on the story map (`MAX_ACTIVE_CHARACTERS = 8` in `backend/story_engine.py`, `MAX_DISPLAY_CHARACTERS = 8` in `frontend/src/lib/mapLayout.ts`). Older character IDs are archived internally so returning characters merge cleanly without losing IDs or locked name overrides. This supersedes the earlier "lift the 8-character cap" proposal, which was never shipped.
- **Why**: Keeps the SVG map readable and collision-free at every viewport while preserving full character history in the backend.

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
- **Decision**: Use `od-IN` for Odia (not `or-IN`), `criteria` + `instructions` for `sarvam-prism` `choice` questions at `POST /v2/systemone`, and an `init` JSON control frame (`{"type":"init","session_id":"...","keyterms":[...]}`) as the first `/ws/stt` message, with reconnect sync for `saaras:v4` (max 50 terms, <= 64 chars).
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
  - `POST /api/intent` calls `sarvam-prism` (`POST /v2/systemone`) with 11 semantic intents (`story`, `explain`, `change_language`, `who_is`, `fix_name`, `define_word`, `create_page`, `go_to_index`, `pause`, `resume`, `close`), 11 supported languages (`od-IN` for Odia) + `unsupported`, optional character choice, detected-language + recent-context state, and `INTENT_CONFIDENCE_THRESHOLD=0.7` fallback to `story`.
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
