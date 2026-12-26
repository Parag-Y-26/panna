# Panna (पन्ना) — System Design

## 1. Storage Schema (Phase 2+ Browser `localStorage`, Zero Server DB)
> **Phase 1 note**: Transcripts are held in React memory only (`usePannaMachine.ts`). Browser `localStorage` chapter persistence below is deferred to Phase 2+. Audio is **never** stored anywhere in any phase (memory-only streaming buffers discarded immediately after use).

Key: `panna.state.v1`

```ts
interface PannaPersistedState {
  version: 1;
  explanationLanguage: ExplanationLangCode; // default "hi-IN", persists globally
  chapters: Chapter[];
  lastActiveChapterId: string | null;
}

interface Chapter {
  id: string;                 // UUID
  number: number;             // 1, 2, 3...
  title: string;              // Auto-generated strictly from read text, else "Chapter N"
  titleIsAuto: boolean;
  createdAt: string;          // ISO timestamp
  updatedAt: string;          // ISO timestamp
  sentences: Sentence[];
  storyMap: StoryMap;
  nameCorrections: NameCorrection[]; // Always win over LLM output
}

interface Sentence {
  id: string;                 // "s1", "s2", ... (stable IDs for evidence highlighting)
  text: string;
  langHint?: string;
  timestamp: string;
}

interface StoryMap {
  characters: CharacterNode[]; // No hard 8-cap; layout scales gracefully as cast grows
  relationships: RelationshipEdge[];
  events: StoryEvent[];        // Shown down the margin
  summaryLines: string[];      // Max 3 lines in explanationLanguage
  summaryLanguage: ExplanationLangCode;
  lastAnalyzedSentenceIndex: number; // Enables incremental updates
  revision: number;
}

interface CharacterNode {
  id: string;                 // Stable ID across updates & language switches
  canonicalName: string;      // Current display name (reader correction wins)
  aliases: string[];          // Merged pronouns/descriptors ("he", "the boy")
  shortRole: string;          // Brief note strictly from read text (in explanationLanguage)
  uncertain: boolean;         // True -> dashed border + "?" badge
  lockedByReader: boolean;    // True -> LLM may never overwrite canonicalName
  x: number;                  // Stable normalized anchor (0..1) so map grows smoothly
  y: number;
  firstSeenSentenceId: string;
  lastSeenSentenceId: string;
}

interface RelationshipEdge {
  id: string;
  sourceId: string;
  targetId: string;
  label: string;              // 1–3 words strictly from read text (in explanationLanguage)
  uncertain: boolean;
}

interface StoryEvent {
  id: string;
  sentenceId: string;
  label: string;              // Short margin note in explanationLanguage
}

interface NameCorrection {
  wrongName: string;
  rightName: string;
  characterId?: string;
  createdAt: string;
}
```

## 2. Supported Explanation Languages (Phase 2+ `languages.py`; `od-IN` Active in `smoke_test.py`)
Important Sarvam BCP-47 note: **Odia uses `od-IN`** (verified from `docs.sarvam.ai`).

| Code | Language | Native Script Name |
| --- | --- | --- |
| `hi-IN` | Hindi (default) | हिन्दी |
| `bn-IN` | Bengali | বাংলা |
| `gu-IN` | Gujarati | ગુજરાતી |
| `kn-IN` | Kannada | ಕನ್ನಡ |
| `ml-IN` | Malayalam | മലയാളം |
| `mr-IN` | Marathi | मराठी |
| `od-IN` | Odia | ଓଡ଼ିଆ |
| `pa-IN` | Punjabi | ਪੰਜਾਬੀ |
| `ta-IN` | Tamil | தமிழ் |
| `te-IN` | Telugu | తెలుగు |
| `en-IN` | English | English |

## 3. Verified Sarvam API Contracts

### 3.1 Realtime STT — `saaras:v4`
- Upstream WS: `wss://api.sarvam.ai/speech-to-text-realtime/ws`
- Auth header: `api-subscription-key: $SARVAM_API_KEY`
- Query params:
  - `model=saaras:v4`
  - `language_code=auto`
  - `mode=codemix`
  - `sample_rate=16000`
  - `encoding=linear16`
  - `keyterms=<JSON array of strings>` (optional; max 50 terms, max 64 chars each)
- Audio format: mono 16-bit signed linear PCM, 16 kHz.
- Never log or write raw audio bytes.

### 3.2 Intent Router — `sarvam-prism`
- Endpoint: `POST https://api.sarvam.ai/v2/systemone`
- Auth header: `api-subscription-key: $SARVAM_API_KEY`
- Schema rules (verified):
  - Allowed keys only (unknown keys like `instruction` instead of `instructions` return HTTP `422`).
  - `choice` type uses `instructions` + `criteria` (`{ option_id: description }`, 2–255 options).
  - `noul` type uses `instructions` (yes/no).
  - `score` type uses `instructions` + ordered levels (2–10 levels).
- One batched call evaluates:
  - `intent` (`choice`): `story`, `explain`, `change_language`, `who_is`, `fix_name`, `define_word`, `create_page`, `go_to_index`, `pause`, `resume`, `close`.
  - `target_language` (`choice`): all 11 supported codes + `unsupported`.
  - `target_character` (`choice`, included when characters exist): existing character IDs + `none`.
- Semantic criteria only: `INTENT_CRITERIA` defines each intent by communicative goal, speech act, and addressee (assistant-directed vs. story prose) with no fixed trigger words or phrase lists. Instructions explicitly cover Devanagari, other Indic scripts, English, code-mixed Hinglish/Minglish, and Romanized transliteration from STT script drift.
- Context passed in `state`: `current_sentence`, `previous_two_sentences`, `recent_context` (last 3 utterances), `pause_ms`, `app_state`, `known_characters`, `detected_language`, and `language_probability`.
- Threshold rule:
  - Default `INTENT_CONFIDENCE_THRESHOLD=0.7` (configurable in `.env`, tuned on the 74-case eval).
  - If top intent probability < threshold (or `close` < 0.85 extra safety guard), fall back to `story`.
  - `/api/intent` returns diagnostics: `intent`, `raw_intent`, `confidence`, `threshold`, `used_fallback`, `probabilities`, `target_language`, `target_character`, `detected_language`, and `language_probability`.

### 3.3 Story Understanding / Q&A / Recap — `sarvam-105b`
- OpenAI-compatible chat completions endpoint: `POST https://api.sarvam.ai/v1/chat/completions`
- Auth header: `api-subscription-key: $SARVAM_API_KEY` (or Bearer, checked against live SDK).
- Model: `sarvam-105b`
- Strict JSON output (`response_format` + server-side Pydantic validation + 1 retry on malformed JSON).
- Hard prompt constraints:
  - ONLY use provided `sentences` array. Explicitly forbid external knowledge of famous books, movies, or sequels.
  - Preserve existing character IDs and positions/aliases; **grow incrementally** (never drop or invent characters or relationships).
  - Reader `nameCorrections` are authoritative and always win.
  - Relationship labels strictly 1–3 words (validated & trimmed server-side).
  - Summary strictly <= 3 lines (validated server-side).
  - Spoken explanation text uses everyday spoken phrasing in the target language's native script.

### 3.4 TTS — `bulbul:v4-flash`
- Endpoint: `POST https://api.sarvam.ai/text-to-speech`
- Auth header: `api-subscription-key: $SARVAM_API_KEY`
- Body:
  - `text` (max 2,500 chars; backend splits cleanly if longer)
  - `language_code` (from verified 11-code table; matches `sarvamai==0.1.52` `TextToSpeechClient.convert`)
  - `model`: `"bulbul:v4-flash"`
  - `speaker`: configured persona (default `"shubh_enhi_ads"` or env-overridable per language)
  - `pace`: `0.95` (range `0.5`–`2.0`)
- Response audio returned straight to browser as bytes/base64 (never saved to disk).

## 4. Backend Internal API (`FastAPI`)

### 4.1 Phase 1 Active Endpoints (`backend/main.py`, `backend/schemas.py`, `backend/sarvam_client.py`)

| Method / Path | Contract |
| --- | --- |
| `GET /api/health` | Returns `HealthResponse`: `{"status": "ok", "has_api_key": bool, "sarvam_stt_model": "saaras:v4", "phase": 1}` (never exposes `SARVAM_API_KEY`). |
| `WS /ws/stt` | First client frame must be `{"type":"init","session_id":"<16-128 URL-safe chars>","keyterms":[...]}` (no query params). Proxies in memory to `saaras:v4` realtime WS (`language_code=auto`, `mode=codemix`, `sample_rate=16000`, `encoding=linear16`). |

`WS /ws/stt` wire contract (validated by Pydantic v2 models in `backend/schemas.py`):
- **Client → Server**:
  - First frame: `InitControl` `{"type": "init", "session_id": string, "keyterms"?: string[], "language_code"?: string, "mode"?: "codemix" | "transcribe"}` (required within 5s; invalid/missing closes with `1008 invalid_session_id`).
  - Binary frames: 16 kHz mono signed 16-bit PCM (little-endian).
  - JSON control frames:
    - `{"type": "ping"}`
    - `KeytermsControl`: `{"type": "update_keyterms", "keyterms": string[], "language_code"?: string}` (sanitized: unique non-empty strings, max 50 items, max 64 chars each; throttled to one update per 2s).
    - `SttConfigControl`: `{"type": "update_stt_config", "language_code"?: string, "mode"?: "codemix" | "transcribe"}` — forwarded as a `saaras:v4` `config.update` frame (applies at the next utterance boundary; `language_code: "auto"` re-arms auto-LID and resets the sticky language).
- **Server → Client JSON events**:
  - `TranscriptEvent`: `{"type": "partial" | "final", "text": string, "pause_ms": int, "language_code"?: string, "language_probability"?: number, "timestamp": string}` (`language_code` is normalized to Panna's canonical `od-IN`; `language_probability` comes from upstream `language_confidence` when `language_code=auto`).
  - `StatusEvent`: `{"type": "status", "status": "connected" | "reconnecting" | "error", "message"?: string, "timestamp": string}`
  - `ErrorEvent`: `{"type": "error", "code": string, "message": string, "timestamp": string}` (missing `SARVAM_API_KEY` emits `code: "missing_api_key"` and closes cleanly; never fakes transcripts).

### 4.2 Planned Phase 2+ Endpoints (Deferred — Not Implemented in Phase 1)

| Method / Path | Purpose |
| --- | --- |
| `GET /api/languages` | Returns supported 11 explanation languages |
| `POST /api/intent` | Evaluates one final sentence with `sarvam-prism` |
| `POST /api/story/analyze` | Incrementally updates `StoryMap` + suggests chapter title if missing |
| `POST /api/story/translate` | Redraws existing `StoryMap` labels/summary/roles in a new explanation language (keeps same IDs & people) |
| `POST /api/story/who-is` | Short spoken explanation of one character strictly from read text |
| `POST /api/story/fix-name` | Extracts corrected name spelling via `sarvam-105b` and applies winner-takes-all rule |
| `POST /api/story/recap` | Short spoken "Previously…" recap for reopening a saved chapter |
| `POST /api/qa/generate` | Generates `N` spoiler-free oral Q&A questions anchored to `evidenceSentenceId` |
| `POST /api/qa/grade` | Grades reader's spoken answer; returns `{ correct, feedback, evidenceSentenceId, evidenceQuote, wrongPartExplanation }` |
| `POST /api/tts` | Synthesizes text via `bulbul:v4-flash` and returns `audio/wav` bytes |

## 5. Security, Privacy & Error Handling
- **Secrets**: `SARVAM_API_KEY` read only from `backend/.env` / environment in `backend/sarvam_client.py` (Phase 1; later `config.py`). Never printed, logged, serialized, returned in `/api/health`, or present in `frontend/`.
- **Env Config (`backend/.env.example`)**: `SARVAM_API_KEY`, `SARVAM_STT_MODEL=saaras:v4`, `CORS_ORIGINS=http://localhost:5173,http://127.0.0.1:5173`, `SLEEP_TIMEOUT_SECONDS=120`.
- **Audio Privacy**: Zero temp files, zero disk writes, zero audio in `localStorage`, `sessionStorage`, or IndexedDB.
- **Input Validation**: Strict Pydantic v2 bounds (`keyterms` sanitized to max 50 unique non-empty strings, <= 64 chars each; Phase 2+ adds max sentence length, valid BCP-47 enum, Q&A count 1–10).
- **CORS**: Restricted to configured local dev origins (`http://localhost:5173`, `http://127.0.0.1:5173`).
- **Failures & Retries**:
  - Missing `SARVAM_API_KEY` → emit explicit `error` (`code: "missing_api_key"`) / `status` event and close cleanly; never fake transcripts or silently mock.
  - WebSocket disconnects → frontend preserves all printed text and reconnects with exponential backoff (`1s` → `2s` → `4s` → max `10s`).
  - Phase 2+: Story/LLM invalid JSON retries once then keeps previous map intact; TTS failure falls back gently to text; unsupported language stays on current language; `DEV_MOCK=true` adapter is deferred to Phase 2+.

## 6. Cost & Credit Guardrails
- Mic stays completely off until the user taps the book cover.
- `SLEEP_TIMEOUT_SECONDS=120`: 120 seconds of silence triggers `sleeping` mode and closes the upstream `saaras:v4` WebSocket.
- Phase 2+: Mic input is ignored (not sent upstream) while Panna is speaking (`speaking` state).
- Dynamic `keyterms` truncated to 50 unique terms, <= 64 chars each.
