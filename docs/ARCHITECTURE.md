# Panna (पन्ना) — Architecture

## 1. Tech Stack
- **Backend**: Python 3.11+ / FastAPI + `uvicorn` + `httpx` + `websockets` + `pydantic` + `python-dotenv` (+ `sarvamai` if compatible with the installed Python).
  - Holds `SARVAM_API_KEY` exclusively in backend environment (`backend/.env`, gitignored).
  - Stateless relative to chapters and audio: never stores user audio on disk, no database.
- **Frontend**: Vite + React + TypeScript (`strict: true`) + CSS tokens (zero heavy UI libraries, zero charting/diagram frameworks).
  - **Phase 1**: Holds transcripts in memory only (zero audio persistence; `localStorage` chapter history arrives with Book Index in Phase 2+).
  - Captures mic audio at 16 kHz mono signed 16-bit PCM (little-endian) via `AudioWorklet` (with `ScriptProcessorNode` fallback) and streams binary frames over WebSocket to FastAPI.
- **Sarvam AI Products**:
  - **Phase 1 (active)**: `saaras:v4` realtime WebSocket for live speech-to-text (`language_code=auto`, `mode=codemix`, handshake `keyterms`). All 4 endpoints are also probed by the opt-in CLI `backend/smoke_test.py`.
  - **Phase 2+ (deferred — not built in Phase 1)**:
    1. `sarvam-prism` (`POST /v2/systemone`) — fast typed intent routing and option picking.
    2. `sarvam-105b` (chat completions, strict JSON output) — incremental story map updates, name extraction/corrections, chapter auto-title, "Previously…" recap, oral Q&A generation & evidence-grounded grading.
    3. `bulbul:v4-flash` (`POST /text-to-speech`) — spoken audio in 11 languages.

## 2. Folder Structure (Phase 1 Flat Layout)
Phase 1 intentionally uses a flat layout. Deferred Phase 2+ modules (`backend/app/languages.py`, `backend/app/prompts.py`, `services/` adapters for Prism/LLM/TTS, `BookIndex.tsx`, `StoryMapCanvas.tsx`, `roughInk.ts`, `svgLayout.ts`, `storage.ts`, `audioPlayer.ts`, and `mock_adapter.py`) are not created yet.

```text
Panna/
├── .gitignore                   # Protects .env, .env.* (keeps .env.example), venvs, caches, node_modules, dist, audio files
├── docs/                        # Project specs, decisions, rules, task list
│   ├── DESIGN.md
│   ├── ARCHITECTURE.md
│   ├── SYSTEM_DESIGN.md
│   ├── RULES.md
│   ├── WORKFLOW.md
│   ├── TASKS.md
│   └── DECISIONS.md
├── backend/
│   ├── main.py                  # FastAPI app, CORS, GET /api/health, WS /ws/stt
│   ├── sarvam_client.py         # SaarasRealtimeProxy (saaras:v4 WS proxy) + endpoint constants/checkers for smoke_test.py
│   ├── schemas.py               # Strict Pydantic v2 models (HealthResponse, TranscriptEvent, StatusEvent, ErrorEvent, KeytermsControl)
│   ├── smoke_test.py            # CLI connectivity check for all 4 Sarvam endpoints (saaras:v4, sarvam-prism, sarvam-105b, bulbul:v4-flash)
│   ├── .env.example             # Env template (no real secrets)
│   └── requirements.txt         # FastAPI, uvicorn[standard], websockets, httpx, pydantic, python-dotenv (+ sarvamai if compatible)
└── frontend/
    ├── index.html               # Title + Literata & Noto Serif Indic Google Fonts
    ├── vite.config.ts           # Dev proxy (/api, /ws -> http/ws 127.0.0.1:8000, ws: true)
    ├── tsconfig.json            # strict: true, zero any
    ├── package.json
    ├── public/
    │   └── pcm-processor.js     # Optional AudioWorklet processor (16 kHz mono PCM16)
    └── src/
        ├── main.tsx
        ├── App.tsx              # Book shell (BookCover -> PrintedPage + InkDot)
        ├── vite-env.d.ts        # Vite client type declarations
        ├── types/
        │   └── panna.ts         # Phase 1 TS types matching backend schemas
        ├── styles/
        │   ├── tokens.css       # Paper, vignette, cover, ink, hairline, vermilion, font tokens
        │   └── book.css         # Closed cover, printed page, preface, ink fade, ink dot
        ├── components/
        │   ├── BookCover.tsx    # Closed cover ("Panna" / "पन्ना"), tap unlocks AudioContext + mic
        │   ├── PrintedPage.tsx  # Zero-button printed page, preface phrases, live wet/dry ink
        │   └── InkDot.tsx       # Single corner state indicator dot (aria-label only)
        └── hooks/
            ├── useAudioStream.ts  # AudioWorklet + ScriptProcessorNode fallback, WS /ws/stt, backoff, 120s sleep, updateKeyterms
            └── usePannaMachine.ts # Phase 1 state: view, dotState, finalLines, partialText, connectionNotice
```

## 3. Data Flow

### Phase 1: Live Speech-to-Text Streaming (Active)
```text
Closed BookCover (mic strictly OFF, AudioContext locked)
  → Tap cover once (or Enter/Space)
  → Unlocks Web AudioContext, requests mic permission, opens PrintedPage
  → useAudioStream opens WS /ws/stt (optional ?keyterms=<JSON string array>)
  → Captures 16 kHz mono signed 16-bit little-endian PCM frames (RAM only, zero disk/storage writes)
  → Sends binary frames over WS /ws/stt (plus optional JSON control: {"type":"ping"} or {"type":"update_keyterms","keyterms":[...]})
  → FastAPI (backend/main.py) proxies in memory via SaarasRealtimeProxy (backend/sarvam_client.py)
  → wss://api.sarvam.ai/speech-to-text-realtime/ws (model=saaras:v4, language_code=auto, mode=codemix, sample_rate=16000, encoding=linear16)
  → Server emits JSON events:
     • {"type":"partial"|"final", "text": string, "pause_ms": int, "timestamp": string}
     • {"type":"status", "status":"connected"|"reconnecting"|"error", "message"?: string, "timestamp": string}
     • {"type":"error", "code": string, "message": string, "timestamp": string}
  → PrintedPage renders finalLines in iron-gall ink and partialText softly as wet/fading ink
```
- If `SARVAM_API_KEY` is missing, `sarvam_client.py` emits an explicit `error` (`code: "missing_api_key"`) / `status` JSON event and closes cleanly — never faking transcripts or silently mocking.
- Before any speech arrives, `PrintedPage` prints 4 soft preface phrases (`"Wait, what just happened?"`, `"Tamil mein batao"`, `"Yeh Ravi kaun hai?"`, `"Bas, aaj ke liye itna"`).
- Unexpected WS drops trigger exponential backoff reconnect (`1s`, `2s`, `4s`, max `10s`) while preserving all printed text.
- 120 seconds of silence transitions `dotState` to `sleeping` and closes the upstream WS; tapping the reading page while sleeping wakes the stream.

### Planned Phase 2+: Full Voice Companion Pipeline (Deferred)
On each final sentence (once Phase 2+ is built):
1. Show sentence immediately on `PrintedPage` (optimistic ink).
2. `POST /api/intent` → `sarvam-prism` (`/v2/systemone`) returns calibrated probabilities.
3. Apply threshold (initial `0.7`, `close_chapter` stricter `0.85`; unsure => treat as `story`).
   - `story`: keep on page, append to chapter transcript.
   - `explain` / `who_is` / `fix_name`: `sarvam-105b` updates incremental `StoryMapCanvas` and speaks via `bulbul:v4-flash`.
   - `change_language` / `pause` / `resume` / `return_to_reading`: update persistent explanation language or state view.
   - `qa_start` / `qa_answer`: on-demand oral Q&A anchored to `evidenceSentenceId` (wrong answers flip to `PrintedPage` with vermilion wash).
   - `open_chapter` / `close_chapter`: personal `localStorage` Book Index with spoken "Previously…" recap and close confirmation.

## 4. App State Machine

### Phase 1 State (`frontend/src/hooks/usePannaMachine.ts`)
- `view`: `"cover" | "reading"`
- `dotState`: `"listening" | "thinking" | "speaking" | "sleeping"`
- `finalLines`: `Array<{ id: string; text: string; pauseMs: number; timestamp: string }>`
- `partialText`: `string`
- `connectionNotice`: `string | null` (subtle literary ink whisper only when missing API key, mic denied, or disconnected — zero modals, banners, or buttons)

Transitions:
- Cover tap → unlocks audio/mic, transitions `view` to `"reading"`, connects `WS /ws/stt`.
- 120s silence → transitions `dotState` to `"sleeping"`, closes upstream WS to save credits.
- Page tap while `dotState === "sleeping"` → wakes mic stream and reconnects `WS /ws/stt`.

### Planned Phase 2+ Extended Modes (Deferred)
- `index`, `map`, `paused`, `qa_ask_count`, `qa_active`, `confirming_close`, plus `paused` dot ring state and echo suppression while `speaking` (tap interrupts TTS).

## 5. Keyterm Synchronization Strategy
`saaras:v4` accepts `keyterms` (JSON array, max 50 unique terms, max 64 chars each) in the WebSocket handshake URL.
- Phase 1 already exposes `{"type": "update_keyterms", "keyterms": [...]}` on `WS /ws/stt`, `SaarasRealtimeProxy` reconnect handling in `backend/sarvam_client.py`, and `updateKeyterms(terms)` in `frontend/src/hooks/useAudioStream.ts`.
- In Phase 2+, whenever `sarvam-105b` extracts new character names or the reader fixes a spelling, the frontend pushes an updated `keyterms` list so FastAPI cleanly replaces the upstream Sarvam WS without dropping the browser WS or losing printed text.

## 6. Deployment Readiness (Future Step)
Currently built for local dev (`localhost:5173` proxying `/api` and `/ws` to `127.0.0.1:8000`). Keeping API routes under `/api/*`, WS under `/ws/*`, and relative URLs in the frontend lets us later serve the built `frontend/dist` directly from FastAPI in a single container without changing application logic.
