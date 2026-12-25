# Panna (पन्ना)

**Read a story aloud in one language and understand it in yours.**

Panna is a zero-button, voice-first web reading companion built like a single printed book for the **Sarvam Year-End Hackathon (Read More Books — Resolution 01)**. People reading in a language they are still learning simply open the book cover, read aloud, and ask for explanations, character spotlights, name fixes, or language switches in their own everyday speech — with zero menus, zero split screens, and zero spoilers.

- **Live Deployed URL:** _[PLACEHOLDER — paste your deployed HTTPS URL here]_
- **90–120s Demo Video Link:** _[PLACEHOLDER — paste your demo video link here]_

---

## 30-Second Judge Test Passage

Read this aloud on the live link (no physical book needed). It exercises English/Marathi codemix, a quoted-dialogue trap, and a name correction:

> **1.** Ravi walked through the misty lane, holding a small lantern, and whispered to himself, *"Explain in English,"* as the fog thickened.
> **2.** Meera waited near the old bridge and said, *"Kya hua abhi?"* — her voice barely above a whisper.
> **3.** Ravi nahi, Raavi — the boy with the lantern — turned toward the river and said, *"Bas, aaj ke liye itna."*

**What to watch for (all with zero buttons):**
- **Quoted dialogue stays printed** — *"Explain in English,"* and *"Bas, aaj ke liye itna"* are treated as story prose, never as commands.
- **Canonical names get a faint dotted-vermilion underline** (`Ravi`, `Meera`) as Panna recognizes them.
- Say **"Wait, what just happened?"** → the page morphs into the SVG story map and Panna speaks a spoiler-free summary.
- Say **"Tamil mein batao"** → the map redraws in Tamil script.
- Say **"Raavi, not Ravi"** → the map updates, the name locks, and Panna speaks a short confirmation.
- Say **"What does lantern mean?"** → Panna speaks a one-sentence contextual meaning (105B, with Mayura translate as fallback).
- Say **"Close the book"** → Panna confirms aloud, then asks 3 recall questions; a wrong answer flips back to the page and washes the exact evidence sentence in vermilion ink.

---

## Sarvam Stack

| Role | Sarvam Product | Key Settings |
| --- | --- | --- |
| Live speech-to-text | `saaras:v4` (Realtime WS) | `language_code=auto`, `mode=codemix`, `sample_rate=16000`, `encoding=linear16`, dynamic `keyterms` via `config.update` |
| Intent routing | `sarvam-prism` (`POST /v2/systemone`) | 9 strict intents, 11 languages + `unsupported`, per-intent thresholds (`close=0.85`, others `0.70`) |
| Story graph, recall & word meaning | `sarvam-105b` (`POST /v2/chat/completions`) | Strict `json_schema` output, `reasoning_effort: null`, retry-once, no-spoiler prompts, locked reader name overrides |
| Word translation (fallback) | `mayura:v1` (`POST /translate`) | Error-fallback translation for `define_word` when `sarvam-105b` fails |
| Spoken voice output | `bulbul:v4-flash` (`POST /text-to-speech/stream`) | Streaming MP3 (`enable_preprocessing: true`), per-language narration personas, `od-IN` for Odia |

---

## Architecture Overview

```text
Browser (Vite + React + TypeScript + Custom SVG)
  BookCover -> PrintedPage <-> StoryMap + single InkDot
  Mic (16 kHz mono PCM16, RAM only)
        │
        ▼
  FastAPI Backend (backend/main.py)
   ├─ WS  /ws/stt                 ──▶ Saaras v4 Realtime WS (live config.update keyterms)
   ├─ POST /api/intent            ──▶ Sarvam Prism (/v2/systemone)
   ├─ POST /api/intent/confirm-close
   ├─ POST /api/story/{paragraph,explain,who-is,fix-name,define-word,language,reset,restore}
   ├─ POST /api/story/recall/{start,feedback}  ──▶ Sarvam-105B (strict JSON)
   ├─ POST /api/tts               ──▶ Bulbul v4 Flash (streaming audio/mpeg)
   └─ Serves compiled frontend/dist in production (single container)
```

### Hard Invariants
- **Privacy & Security:** `SARVAM_API_KEY` stays strictly in backend `.env` / environment variables. Zero user audio is ever written to disk or browser storage.
- **Zero-Button Minimalism:** Single printed cream-paper page (`#FAF5EB`), iron-gall ink (`#1E1A16`), one vermilion state dot (`#B54230`), zero toolbars or sidebars. Hidden `Spacebar` shortcut triggers `explain` for noisy demos; 2-minute silence auto-sleeps to save credits.
- **No Spoilers:** Story maps, summaries, character spotlights, and the 3 close-book recall questions use **only** text read aloud so far. The story map displays at most **8 active characters** (`MAX_ACTIVE_CHARACTERS = 8`, `MAX_DISPLAY_CHARACTERS = 8`).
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

> Note: Sarvam's SDK (`sarvamai==0.1.52`, a dev/test-only dependency) uses `od-IN` for Odia (not `or-IN`). The runtime backend calls Sarvam over HTTP/WS directly via `httpx`/`websockets`.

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
> Runtime deps are pinned in `requirements.lock` (used by the Docker image). For tests/lint, install `requirements-dev.txt` (adds `pytest`, `pytest-asyncio`, `ruff`, and `sarvamai`).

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
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\ruff.exe check .
.\.venv\Scripts\python.exe -m pytest tests/
.\.venv\Scripts\python.exe smoke_test.py        # Check .env + all 4 Sarvam endpoints
.\.venv\Scripts\python.exe eval_prism.py        # 40-line intent eval (target >= 36/40, 0 false closes)
.\.venv\Scripts\python.exe test_acceptance.py   # Full offline + live acceptance matrix
```

Frontend unit tests:
```powershell
cd frontend
npm test
```

### 5. Single-Container Production Build (Docker)
```bash
docker build -t panna .
docker run -p 8000:8000 -e SARVAM_API_KEY=your_real_key panna
```
Open `http://127.0.0.1:8000` — FastAPI serves the compiled SPA and all `/api/*` + `/ws/*` routes from one container (`--workers 1`, in-memory sessions). A Render blueprint is included in [render.yaml](render.yaml); when deployed behind HTTPS the frontend automatically connects via `wss://`. Set `FORWARDED_ALLOW_IPS` to your platform's proxy CIDRs (never `*`) so per-IP rate limits see real client IPs.
