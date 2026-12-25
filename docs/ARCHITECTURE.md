# Panna (पन्ना) — Architecture

## 1. Tech Stack
- **Backend**: Python 3.12 / FastAPI + `uvicorn` + `httpx` + `websockets` + `pydantic` + `python-dotenv`.
  - Holds `SARVAM_API_KEY` exclusively in backend environment (`backend/.env`, gitignored).
  - Stateless relative to chapters and audio: never stores user audio on disk, no database.
  - Runtime dependencies are pinned in `backend/requirements.lock`; dev/test tools live in `backend/requirements-dev.txt`.
- **Frontend**: Vite + React + TypeScript (`strict: true`) + CSS tokens (zero heavy UI libraries, zero charting/diagram frameworks).
  - Holds transcripts, story graph, and session state in memory, and persists **text-only** chapter state (`finalLines` with `status === 'story'`, `storyGraph`, `lockedNameOverrides`, `explanationLanguage`) in `localStorage` under the versioned key `panna_chapter_v1` (see `frontend/src/lib/chapterStorage.ts`). **Never** stores audio buffers, PCM frames, or blobs in `localStorage` or on disk; no `sessionStorage`/`IndexedDB`. Sessions are keyed by a per-tab `session_id` generated with `crypto.getRandomValues`; on reopen, `POST /api/story/restore` rehydrates the backend session and Panna speaks a brief "Previously…" recap.
  - Captures mic audio at 16 kHz mono signed 16-bit PCM (little-endian) via `AudioWorklet` (with `ScriptProcessorNode` fallback) and streams binary frames over WebSocket to FastAPI.
- **Sarvam AI Products (all shipped)**:
  1. `saaras:v4` realtime WebSocket — live speech-to-text (`language_code=auto`, `mode=codemix`, dynamic `keyterms`).
  2. `sarvam-prism` (`POST /v2/systemone`) — fast typed intent routing and option picking.
  3. `sarvam-105b` (chat completions, strict JSON output) — incremental story map updates, name extraction/corrections, 11-language redraw, 3-question recall generation & feedback, contextual word meanings.
  4. `bulbul:v4-flash` (`POST /text-to-speech/stream`) — streaming spoken audio in 11 languages (in-memory only).
  5. `mayura:v1` (`POST /translate`) — error-fallback translation for `define_word` when `sarvam-105b` fails.

## 2. Folder Structure (Flat Layout)

```text
Panna/
├── .github/workflows/ci.yml     # CI: backend (ruff, pytest, acceptance) + frontend (tsc, vitest, build)
├── .gitignore                   # Protects .env, .env.* (keeps .env.example), venvs, caches, node_modules, dist, audio files
├── Dockerfile                   # Single-container build (frontend dist + FastAPI runtime)
├── render.yaml                  # Render blueprint
├── docs/                        # Project specs, decisions, rules, task list
│   ├── DESIGN.md
│   ├── ARCHITECTURE.md
│   ├── SYSTEM_DESIGN.md
│   ├── RULES.md
│   ├── WORKFLOW.md
│   ├── TASKS.md
│   └── DECISIONS.md
├── backend/
│   ├── main.py                  # FastAPI app, lifespan HTTP pool, ASGI security headers, all HTTP + WS routes, SPA serving
│   ├── sarvam_client.py         # Settings cache, SaarasRealtimeProxy, Prism/105B/TTS clients
│   ├── story_engine.py          # In-memory StoryEngine (sessions, graph merge, language redraw, recall)
│   ├── schemas.py               # Strict Pydantic v2 models + sanitizers
│   ├── requirements.txt         # Direct runtime deps
│   ├── requirements.lock        # Fully pinned runtime deps (used by Dockerfile)
│   ├── requirements-dev.txt     # Runtime + pytest, ruff, sarvamai
│   ├── tests/                   # Isolated pytest suite
│   ├── test_acceptance.py       # Offline + live acceptance matrix (PENDING when key unset)
│   ├── smoke_test.py            # CLI connectivity check for all 4 Sarvam endpoints
│   ├── eval_prism.py            # 40-case intent eval
│   └── .env.example             # Env template (no real secrets)
└── frontend/
    ├── index.html               # Title + Literata & Noto Serif Indic Google Fonts
    ├── vite.config.ts           # Dev proxy (/api, /ws -> http/ws 127.0.0.1:8000, ws: true)
    ├── tsconfig.json            # strict: true, zero any
    ├── package.json
    ├── public/
    │   └── pcm-processor.js     # AudioWorklet processor (16 kHz mono PCM16)
    └── src/
        ├── main.tsx
        ├── App.tsx              # Book shell (BookCover -> PrintedPage <-> StoryMap + InkDot)
        ├── vite-env.d.ts        # Vite client type declarations
        ├── types/
        │   └── panna.ts         # TS types matching backend schemas
        ├── styles/
        │   ├── tokens.css       # Paper, vignette, cover, ink, hairline, vermilion, font tokens
        │   └── book.css         # Closed cover, printed page, story map, ink dot, focus-visible states
        ├── lib/
        │   └── mapLayout.ts     # Deterministic SVG story-map layout (max 8 characters) + layout audit
        ├── components/
        │   ├── BookCover.tsx    # Closed cover ("Panna" / "पन्ना"), tap unlocks AudioContext + mic
        │   ├── PrintedPage.tsx  # Zero-button printed page, preface phrases, live wet/dry ink
        │   ├── StoryMap.tsx     # Custom SVG story map (max 8 active characters, lang={explanationLanguage})
        │   └── InkDot.tsx       # Single corner state indicator dot (aria-label only)
        └── hooks/
            ├── useAudioStream.ts  # AudioWorklet + ScriptProcessorNode fallback, WS /ws/stt, backoff, 120s sleep, keyterms
            └── usePannaMachine.ts # Full state machine: view, dotState, appState, story graph, recall, TTS
```

## 3. Data Flow

### Live Speech-to-Text Streaming (`WS /ws/stt`)
```text
Closed BookCover (mic strictly OFF, AudioContext locked)
  → Tap cover once (or Enter/Space)
  → Unlocks Web AudioContext, requests mic permission, opens PrintedPage
  → useAudioStream opens WS /ws/stt (no query params; session_id is sent in the first frame)
  → First client frame MUST be a JSON `init` control message:
       {"type":"init","session_id":"<16-128 URL-safe chars>","keyterms":["..."]}
     (server closes with 1008 invalid_session_id if missing/malformed or not received within 5s)
  → Captures 16 kHz mono signed 16-bit little-endian PCM frames (RAM only, zero disk/storage writes)
  → Sends binary frames over WS /ws/stt (plus JSON control: {"type":"ping"} or
     {"type":"update_keyterms","keyterms":[...]}, throttled to one update per 2s)
  → FastAPI (backend/main.py) proxies in memory via SaarasRealtimeProxy (backend/sarvam_client.py)
  → wss://api.sarvam.ai/speech-to-text-realtime/ws (model=saaras:v4, language_code=auto,
     mode=codemix, sample_rate=16000, encoding=linear16, keyterms in upstream handshake URL)
  → Server emits JSON events:
     • {"type":"partial"|"final", "text": string, "pause_ms": int, "timestamp": string}
     • {"type":"status", "status":"connected"|"reconnecting"|"error", "message"?: string, "timestamp": string}
     • {"type":"error", "code": string, "message": string, "timestamp": string}
  → PrintedPage renders finalLines in iron-gall ink and partialText softly as wet/fading ink
```
- **Origin & rate-limit perimeter**: `_is_ws_origin_allowed` rejects disallowed origins with `1008 forbidden_origin`; in production (`ENV=production`) a missing `Origin` header is also rejected. A sliding-window handshake limit (`RATE_LIMIT_WS_HANDSHAKE_PER_IP = 15`/min) closes excess handshakes with `1008 rate_limited`. Concurrent caps: `MAX_WS_PER_IP = 3`, `MAX_WS_GLOBAL = 20`.
- If `SARVAM_API_KEY` is missing, the server emits an explicit `error` (`code: "missing_api_key"`) / `status` JSON event and closes cleanly — never faking transcripts or silently mocking.
- Before any speech arrives, `PrintedPage` prints 4 soft preface phrases (`"Wait, what just happened?"`, `"Tamil mein batao"`, `"Yeh Ravi kaun hai?"`, `"Bas, aaj ke liye itna"`).
- Unexpected WS drops trigger exponential backoff reconnect (`1s`, `2s`, `4s`, `8s`, `10s`) while preserving all printed text.
- 120 seconds of silence transitions `dotState` to `sleeping` and closes the upstream WS; tapping the reading page while sleeping wakes the stream.

### Full Voice Companion Pipeline (Shipped)
On each final sentence:
1. Show sentence immediately on `PrintedPage` (optimistic ink).
2. `POST /api/intent` → `sarvam-prism` (`/v2/systemone`) returns calibrated probabilities.
3. Apply threshold (`0.7`; unsure => treat as `story`).
   - `story`: keep on page, `POST /api/story/paragraph` appends to the session transcript.
   - `explain`: `POST /api/story/explain` → `sarvam-105b` updates the incremental story graph, then `POST /api/tts` speaks the summary.
   - `who_is`: `POST /api/story/who-is` → spotlight explanation from read text only.
   - `fix_name`: `POST /api/story/fix-name` → locks reader correction and pushes `keyterms` to the active STT proxy.
   - `change_language`: `POST /api/story/language` → redraws graph in the requested language (11 supported + `unsupported`).
   - `pause` / `resume`: update `appState` and dot state.
   - `close`: `CONFIRM_CLOSE` → `POST /api/intent/confirm-close`; on `yes`, `POST /api/story/recall/start` generates 3 spoiler-free questions, each answer graded via `POST /api/story/recall/feedback`, then `POST /api/story/reset` returns to the cover.
4. `POST /api/tts` → `bulbul:v4-flash` returns in-memory WAV bytes; playback is half-duplex (mic muted while speaking).

## 4. App State Machine

### State (`frontend/src/hooks/usePannaMachine.ts`)
- `view`: `"cover" | "reading" | "map"`
- `dotState`: `"listening" | "thinking" | "speaking" | "paused" | "sleeping" | "reconnecting"`
- `appState`: `"READING" | "PAUSED" | "SPEAKING" | "CONFIRM_CLOSE" | "RECALL"`
- `explanationLanguage`: one of the 11 supported BCP-47 codes (default `hi-IN`)
- `finalLines`: `Array<{ id: string; text: string; pauseMs: number; timestamp: string; status: "pending"|"story"|"fading" }>`
- `partialText`: `string`
- `storyGraph`: `{ characters, relationships, events, summary_lines }`
- `focusedCharacterId` / `focusedExplanation`: spotlight focus for "Who is this?"
- `connectionNotice`: `string | null` (subtle literary ink whisper only — zero modals, banners, or buttons)

Transitions:
- Cover tap → unlocks audio/mic, transitions `view` to `"reading"`, connects `WS /ws/stt` and sends `init`.
- 120s silence → transitions `dotState` to `"sleeping"`, closes upstream WS to save credits.
- Page tap while `dotState === "sleeping"` → wakes mic stream and reconnects `WS /ws/stt`.
- Tap while `dotState === "speaking"` → interrupts playback, clears buffer, returns to `READING`.
- Hidden `Spacebar` shortcut triggers `explain` (or wake/interrupt while sleeping/speaking).

## 5. Keyterm Synchronization Strategy
`saaras:v4` accepts `keyterms` (JSON array, max 50 unique terms, max 64 chars each) in the upstream WebSocket handshake URL.
- The browser sends initial `keyterms` in the `init` control frame; mid-session updates use `{"type": "update_keyterms", "keyterms": [...]}` (throttled to 2s).
- `SaarasRealtimeProxy` in `backend/sarvam_client.py` cleanly reconnects the upstream Sarvam WS with the new keyterms without dropping the browser WS or losing printed text.
- `sanitizeKeyterms` deduplicates case-insensitively on both frontend (`toLowerCase()`) and backend (`casefold()`).

## 6. Deployment
Single-container production build: `Dockerfile` builds `frontend/dist` and serves it from FastAPI alongside `/api/*` and `/ws/*` (API/WS routes take precedence). `render.yaml` provides a Render blueprint. When deployed behind HTTPS, the frontend automatically connects via `wss://`. In-memory state (`StoryEngine`, `rate_limiter`, `active_stt_proxies`) requires single-worker execution (`--workers 1`) until externalized.
