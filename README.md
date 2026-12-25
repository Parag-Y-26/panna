# Panna (पन्ना)

**Read a story aloud in one language and understand it in yours.**

Panna is a zero-button, voice-first web reading companion built like a single printed book for the **Sarvam Year-End Hackathon (Read More Books — Resolution 01)**. People reading in a language they are still learning simply open the book cover, read aloud, and ask for explanations, character spotlights, name fixes, or language switches in their own everyday speech — with zero menus, zero split screens, and zero spoilers.

- **Live link:** _[Add deployed URL here]_
- **Demo video:** _[Add demo video URL here]_

---

## Sarvam Stack

| Role | Sarvam Product | Key Settings |
| --- | --- | --- |
| Live speech-to-text | `saaras:v4` (Realtime WS) | `language_code=auto`, `mode=codemix`, `sample_rate=16000`, `encoding=linear16`, dynamic `keyterms` |
| Intent routing | `sarvam-prism` (`POST /v2/systemone`) | 8 strict intents, 11 languages + `unsupported`, `0.7` confidence threshold fallback to `story` |
| Story graph & recall | `sarvam-105b` (Chat Completions) | Strict `json_schema` output, retry-once, no-spoiler prompts, locked reader name overrides |
| Spoken voice output | `bulbul:v4-flash` (`POST /text-to-speech`) | Per-language narration personas, in-memory WAV output (`pace=0.95`), `od-IN` for Odia |

---

## Architecture Overview

```text
Browser (Vite + React + TypeScript + Custom SVG)
  BookCover -> PrintedPage <-> StoryMap + single InkDot
  Mic (16 kHz mono PCM16, RAM only)
        │
        ▼
  FastAPI Backend (backend/main.py)
   ├─ WS  /ws/stt                 ──▶ Saaras v4 Realtime WS (keyterm reconnect)
   ├─ POST /api/intent            ──▶ Sarvam Prism (/v2/systemone)
   ├─ POST /api/intent/confirm-close
   ├─ POST /api/story/{paragraph,explain,who-is,fix-name,language,reset}
   ├─ POST /api/story/recall/{start,feedback}  ──▶ Sarvam-105B (strict JSON)
   ├─ POST /api/tts               ──▶ Bulbul v4 Flash (in-memory audio/wav)
   └─ Serves compiled frontend/dist in production (single container)
```

### Hard Invariants
- **Privacy & Security:** `SARVAM_API_KEY` stays strictly in backend `.env` / environment variables. Zero user audio is ever written to disk or browser storage.
- **Zero-Button Minimalism:** Single printed cream-paper page (`#FAF5EB`), iron-gall ink (`#1E1A16`), one vermilion state dot (`#B54230`), zero toolbars or sidebars. Hidden `Spacebar` shortcut triggers `explain` for noisy demos; 2-minute silence auto-sleeps to save credits.
- **No Spoilers:** Story maps, summaries, character spotlights, and the 3 close-book recall questions use **only** text read aloud so far.
- **Half-Duplex Voice:** While Panna speaks, outgoing mic PCM frames are strictly dropped so it never transcribes itself. Tapping anywhere interrupts audio immediately and returns to reading.
- **Reader Always Wins:** Name corrections lock permanently and push straight into `saaras:v4` `keyterms`. Story dialogue never changes the explanation language.

---

## Supported Languages

- **Reading aloud (STT):** 22 Indian languages + English, including mixed speech (`mode=codemix`, `language_code=auto`).
- **Explanations & Voice (10 Indian languages + English, everyday spoken native script):**

| Language | Code | Native Script |
| --- | --- | --- |
| Hindi (default) | `hi-IN` | हिन्दी |
| Bengali | `bn-IN` | বাংলা |
| Gujarati | `gu-IN` | ગુજરાતી |
| Kannada | `kn-IN` | ಕನ್ನಡ |
| Malayalam | `ml-IN` | മലയാളം |
| Marathi | `mr-IN` | मराठी |
| Odia | `od-IN` | ଓଡ଼ିଆ |
| Punjabi | `pa-IN` | ਪੰਜਾਬੀ |
| Tamil | `ta-IN` | தமிழ் |
| Telugu | `te-IN` | తెలుగు |
| English | `en-IN` | English |

> Note: Sarvam's SDK (`sarvamai==0.1.52`) uses `od-IN` for Odia (not `or-IN`).

---

## Local Setup

### 1. Configure Environment
Copy `backend/.env.example` to `backend/.env` and set your key (never commit `backend/.env`):

```powershell
Copy-Item backend\.env.example backend\.env
# Edit backend\.env -> SARVAM_API_KEY=your_real_key
```

### 2. Backend (Terminal 1)
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000 --reload
```

### 3. Frontend (Terminal 2)
```powershell
cd frontend
npm install
npm run dev
```

Open `http://127.0.0.1:5173`. Tap the closed **पन्ना / Panna** cover once to unlock audio, allow microphone access, and start reading aloud.

### 4. Verification Scripts
```powershell
cd backend
.\.venv\Scripts\python.exe smoke_test.py        # Check .env + all 4 Sarvam endpoints
.\.venv\Scripts\python.exe eval_prism.py        # 40-line intent eval (target >= 36/40, 0 false closes)
.\.venv\Scripts\python.exe test_acceptance.py   # Full offline + live acceptance matrix
```

### 5. Single-Container Production Build
```bash
docker build -t panna .
docker run -p 8000:8000 -e SARVAM_API_KEY=your_real_key panna
```
A Render blueprint is included in [render.yaml](render.yaml). When deployed behind HTTPS, the frontend automatically connects via `wss://`.
