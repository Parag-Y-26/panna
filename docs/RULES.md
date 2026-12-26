# Panna (पन्ना) — Rules & Standards

## 1. Hard Invariants (Never Violate)
1. **Security & Privacy**: `SARVAM_API_KEY` lives ONLY in backend env vars (`.env`, gitignored). Never expose in frontend code, bundles, logs, or git. Never persist user audio to disk or browser storage.
2. **UI Minimalism**: Single printed page. Zero buttons, zero sidebars, zero split screens, zero chrome. One small ink dot shows state (`listening` / `thinking` / `speaking` / `paused` / `sleeping`). Big motion happens ONLY when switching between page and story map (including evidence flip during Q&A).
3. **No Spoilers**: Story map, summaries, chapter titles, recaps, and Q&A use ONLY text read aloud so far in that chapter. Never use outside knowledge of famous books.
4. **Language Rules**: Reading works in 22 Indian languages + English (`codemix`). Explanation defaults to Hindi (`hi-IN`). Supported explanation languages: `hi-IN`, `bn-IN`, `gu-IN`, `kn-IN`, `ml-IN`, `mr-IN`, `od-IN`, `pa-IN`, `ta-IN`, `te-IN`, `en-IN`. Story dialogue never changes the explanation language; only an explicit reader request does, and it persists until changed again. Use everyday spoken language in native script.
5. **Story Map Rules**: Merge aliases/pronouns into one circle; mark uncertain identities with `?`. Never invent relationships. Relationship labels are 1–3 words. Max 3 summary lines. Grow incrementally — never rebuild from scratch. Reader name corrections always win. The map displays **at most 8 active characters** (`MAX_ACTIVE_CHARACTERS = 8` in `backend/story_engine.py`, `MAX_DISPLAY_CHARACTERS = 8` in `frontend/src/lib/mapLayout.ts`); older character IDs are archived internally so returning characters merge cleanly without losing IDs or locked name overrides.
6. **Text-Only Chapter Persistence (Zero Audio Storage)**: Chapters, transcripts, story maps, explanation language, and reader name corrections live in backend memory keyed by an ephemeral per-tab `session_id` (generated with `crypto.getRandomValues`), and **text-only** chapter state (`finalLines` with `status === 'story'`, `storyGraph`, `lockedNameOverrides`, `explanationLanguage`) is persisted in `localStorage` under `panna_chapter_v1` (`frontend/src/lib/chapterStorage.ts`). On reopen, `POST /api/story/restore` rehydrates the session with a brief "Previously…" recap; closing the book clears it. **Never store audio buffers, PCM frames, or blobs in `localStorage` or on disk; no `sessionStorage`, `IndexedDB`, cookies, login, pre-loaded book library, photo scan, plot diagram, or mobile app.**
7. **Close-Book Recall Flow**: Closing the book is never instant. On `close`, Panna asks aloud to confirm (`CONFIRM_CLOSE`); declining returns to reading with zero state loss. Confirming enters `RECALL`: `sarvam-105b` generates **3 short spoiler-free recall questions** strictly from `read_paragraphs`, Panna speaks each question, listens to the answer, gives warm 1-sentence feedback, then closes back to the cover. Wrong answers are gently corrected aloud using only read text.
8. **Voice-First Navigation**: Stay on the story map until the reader asks via voice to return to reading.

## 2. Coding Standards
- Small, focused functions and modules with clear names.
- Zero duplicate logic, zero dead code, zero unused imports.
- Python: type hints on all public functions, Pydantic v2 models for I/O, `ruff`-clean formatting.
- TypeScript: strict mode (`strict: true`), no `any`, explicit types matching backend schemas.
- Deterministic SVG layout & seeded wobble so hand-drawn shapes never flicker.
- Handle empty, malformed, oversized, and network-error inputs explicitly.

## 3. Naming Conventions
- Python files/functions: `snake_case`; classes: `PascalCase`; constants: `UPPER_SNAKE_CASE`.
- React components/files: `PascalCase.tsx`; hooks: `useCamelCase.ts`; utilities/state: `camelCase.ts`.
- CSS custom properties: `--panna-<role>` (e.g., `--panna-paper`, `--panna-ink`, `--panna-vermilion`).
- Chapter/sentence/character IDs: stable opaque strings (`s1`, `c1`, UUIDs).

## 4. Testing Rules
- Automated tests run offline using `mock_adapter` (never burning live credits in unit tests).
- Critical logic must have unit tests:
  - Intent threshold & accidental-close safety guard (`close_chapter` stricter threshold).
  - Story map invariants: alias merge preservation, locked reader name corrections winning, 1–3 word relationship label guard, max 3 summary lines, incremental growth without dropping IDs, and the 8-active-character cap.
  - Language persistence & Odia `od-IN` mapping.
  - Ephemeral session isolation (no browser storage; strict `session_id` validation).
  - Close-book confirmation and 3-question recall flow.
- Real API checks are opt-in scripts/tests gated behind `SARVAM_API_KEY`.
- Never mark a task `[x]` until tests, lint/typecheck, and build succeed.

## 5. Never-Do List
- Never silently fall back to mock data when `DEV_MOCK` is false.
- Never add buttons, dropdowns, modals, or nav bars to the UI.
- Never rebuild the story map from scratch or delete locked reader corrections.
- Never write audio bytes to disk or any browser storage (`localStorage`, `sessionStorage`, `IndexedDB`).
- Never trust LLM JSON without Pydantic validation and retry-once fallback.
- Never hardcode secrets or commit `.env`.
- Never use `or-IN` for Odia with Sarvam TTS, Prism, or Translate — always `od-IN`. The one exception is `saaras:v4` Realtime (`/speech-to-text-realtime/ws`), which requires `or-IN`; normalize at the boundary with `normalize_outbound_stt_lang_code` / `normalize_inbound_stt_lang_code` in `backend/sarvam_client.py`.
