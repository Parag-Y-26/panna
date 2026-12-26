<div align="center">

# पन्ना · Panna

**Read a story aloud in one language, and understand it in yours.**

*A zero-button, voice-first reading companion built like a single printed book for the **Sarvam Year-End Hackathon (Resolution 01: Read More Books)**.*

`Python 3.12` · `FastAPI` · `React + TypeScript + Vite` · `Powered by Sarvam AI`

- **Live Deployed URL:** _[Add deployed HTTPS URL here]_
- **Demo Video (90–120s):** _[Add demo video link here]_
- **Documentation:** [Architecture Overview](docs/ARCHITECTURE.md)

</div>

---

## App Preview

| Closed Book Cover | Ex Libris — Dynamic Customization (BYOK) | Live Reading Page (Zero-Button UI) |
| :---: | :---: | :---: |
| ![Panna Book Cover](docs/assets/book-cover.jpg) | ![Ex Libris Customization](docs/assets/ex-libris-setup.jpg) | ![Panna Live Reading Page](docs/assets/reading-page.jpg) |
| *Tap the debossed **पन्ना / Panna** cover to open the book.* | *Personalize your book's name and add your own Sarvam API key — stored only in a private, encrypted `HttpOnly` cookie.* | *Warm cream paper (`#FAF5EB`), iron-gall ink (`#1E1A16`), a single vermilion status dot (`#B54230`), and natural voice prompts.* |

<!-- Optional: Uncomment once you add a Story Map screenshot
| Live Spoiler-Free SVG Story Map |
| :---: |
| ![Panna Story Map](docs/assets/story-map.jpg) |
| *Say "Wait, what just happened?" and the page morphs into a live character & event map in your language.* |
-->

---

## Why Panna?

Reading a book in a language you are still learning breaks your flow every time you stop to look up a word, forget who a character is, or lose track of the plot.

**Panna** removes every toolbar, menu, and split screen. You open a single printed book, read aloud, and simply speak whenever you want help — in **Hindi, Marathi, Tamil, Telugu, Bengali, Gujarati, Kannada, Malayalam, Odia, Punjabi, or English** (including natural code-mixing like Hinglish). Panna listens, separates story prose from your questions, draws a **spoiler-free SVG story map**, explains words in context, and quizzes your recall when you close the book.

---

## Key Features

### Dynamic Book Customization ("Ex Libris — This book is yours")
- **Personalize Your Companion:** Name your book/reading companion on the flyleaf (`FlyleafSetup`). Your custom name is debossed onto the book cover and dynamically propagated into **Sarvam Prism** wake-word detection and **StoryEngine** prompts.
- **Bring Your Own Key (BYOK) Cookie Vault:** Enter your own Sarvam API key directly on the flyleaf (with a direct link to the Sarvam Dashboard). The key is validated live via `/text-lid`, encrypted with **Fernet AEAD** (AES-128-CBC + HMAC-SHA256), and stored strictly in a private `HttpOnly; SameSite=Strict` cookie — never in browser storage. BYOK sessions also bypass the shared global rate cap.

### Voice-First, Zero-Button Experience
- **Book-Like Minimalism:** Opens from a debossed book cover into a single cream-paper page with one vermilion state dot (`InkDot`) showing listening/thinking/speaking state.
- **Quoted-Dialogue Protection:** Reading dialogue aloud (e.g., *"Explain in English"* or *"Bas, aaj ke liye itna"* inside a story) stays printed as prose and never misfires as a command.
- **Half-Duplex Voice:** While Panna speaks, outgoing microphone PCM frames are strictly dropped so it never transcribes itself. Tap anywhere to interrupt and resume reading.

### Spoiler-Free Story Intelligence
- **Live SVG Story Map:** Ask *"Wait, what just happened?"* (or press `Spacebar` in noisy environments) and the page morphs into a custom-laid-out SVG character and relationship graph (`MAX_ACTIVE_CHARACTERS = 8`) with anchored positions, directional arrows, and selective ink draw-in animations.
- **Character Spotlights & Contextual Definitions:** Ask *"Who is Ravi?"* or *"What does lantern mean?"* for concise, spoken 1-sentence answers grounded **strictly** in what you have read aloud so far — zero spoilers.
- **Reader Always Wins (Name Locking):** Say *"Raavi, not Ravi"* — Panna updates the story map, locks the canonical spelling permanently, underlines recognized names in dotted vermilion on the page, and pushes updated `keyterms` live to `saaras:v4` via `config.update`.
- **Close-Book Recall & Evidence Wash:** Say *"Close the book"* — Panna confirms aloud, then asks 3 short recall questions. If you miss one, the page flips back and washes the exact evidence sentence in vermilion ink.
- **Text-Only Chapter Continuity:** Saves your chapter text and story graph locally (`localStorage`, never audio) with a *"Previously…"* recap and `/api/story/restore` rehydration.

---

## 30-Second Judge Test Passage

Read these three lines aloud on the live link (no physical book needed). It tests English/Hindi/Marathi code-mix, a quoted-dialogue trap, and a live name fix:

> **1.** Ravi walked through the misty lane, holding a small lantern, and whispered to himself, *"Explain in English,"* as the fog thickened.  
> **2.** Meera waited near the old bridge and said, *"Kya hua abhi?"* — her voice barely above a whisper.  
> **3.** Ravi nahi, Raavi — the boy with the lantern — turned toward the river and said, *"Bas, aaj ke liye itna."*

**What to watch for (zero clicks required):**
1. **Quoted dialogue stays prose** — *"Explain in English,"* and *"Bas, aaj ke liye itna"* print cleanly without triggering commands.
2. **Dotted-vermilion name underlines** appear under `Ravi` and `Meera`.
3. Say **"Wait, what just happened?"** → the page morphs into the SVG story map and Panna speaks a spoiler-free summary.
4. Say **"Tamil mein batao"** → the map redraws in Tamil script.
5. Say **"Raavi, not Ravi"** → the name locks across the map and live STT `keyterms`.
6. Say **"What does lantern mean?"** → Panna speaks a one-sentence contextual definition.
7. Say **"Close the book"** → Panna confirms, asks 3 recall questions, and highlights the exact evidence sentence on any missed answer.

---

## System Architecture

```mermaid
flowchart LR
    subgraph Browser["Browser SPA (React + TypeScript + Vite)"]
        UI["BookCover · FlyleafSetup\nPrintedPage · StoryMap SVG"]
        Pretext["@chenglou/pretext\nLive Canvas Layout"]
        Audio["AudioWorklet (pcm-processor.js)\n16 kHz PCM + RMS Speech Gate"]
        Store["localStorage\n(Text-Only Chapter & Profile)"]
    end

    subgraph Backend["FastAPI Backend (Single-Worker, In-Memory)"]
        Vault["BYOK Cookie Vault\n(Fernet AEAD HttpOnly)"]
        WS["WS /ws/stt\nSaarasRealtimeProxy"]
        API["REST /api/*\nIntent · Story · Recall · TTS"]
        Engine["StoryEngine\nNo-Spoiler Graph & State"]
        Cache["Static TTS Cache &\nPer-IP / Global Rate Limiter"]
    end

    subgraph Sarvam["Sarvam AI Platform"]
        STT["saaras:v4\nRealtime STT WS (codemix)"]
        Prism["sarvam-prism\n/v2/systemone (9 Intents)"]
        LLM["sarvam-105b\n/v2/chat/completions (Strict JSON)"]
        Translate["mayura:v1\n/translate (Fallback)"]
        TTS["bulbul:v4-flash\n/text-to-speech/stream (MP3)"]
    end

    Audio -- "16kHz PCM Binary Frames" --> WS
    WS <--> STT
    UI -- "HTTPS JSON + Cookie" --> API
    API --> Vault
    API --> Cache
    API --> Engine
    API --> Prism
    Engine --> LLM
    Engine -. "Fallback" .-> Translate
    API --> TTS
    TTS -- "Streaming audio/mpeg" --> UI
```

---

## Voice Turn Lifecycle

```mermaid
sequenceDiagram
    actor Reader
    participant Mic as AudioWorklet + RMS Gate
    participant BE as FastAPI + StoryEngine
    participant STT as Sarvam saaras:v4
    participant Prism as Sarvam Prism
    participant LLM as Sarvam 105B
    participant TTS as Sarvam bulbul:v4-flash

    Reader->>Mic: Reads aloud or asks a question
    Mic->>BE: 16 kHz linear16 PCM (gated on speech)
    BE->>STT: Stream PCM + dynamic keyterms
    STT-->>BE: Partial & finalized transcript
    BE->>Prism: Classify utterance (9 intents, 11 languages)

    alt Intent == story (or confidence < threshold)
        BE-->>Reader: Append prose & underline canonical names
    else Intent == explain / who_is / define_word / fix_name / recall
        BE->>LLM: Strict JSON schema + read-so-far context only
        LLM-->>BE: Delta graph update / answer / evidence line
        BE->>TTS: Stream spoken reply in explanationLanguage
        Note over Mic: Half-duplex: outgoing mic PCM dropped while speaking
        TTS-->>Reader: Streaming MP3 audio + SVG Story Map update
    end
```

---

## Tech Stack

### Sarvam AI Stack
| Role | Model / Endpoint | Key Configuration |
| :--- | :--- | :--- |
| **Live Speech-to-Text** | `saaras:v4` (Realtime WS) | `language_code=auto`, `mode=codemix`, `16 kHz linear16`, live `keyterms` updates via `config.update` |
| **Intent Routing** | `sarvam-prism` (`POST /v2/systemone`) | 9 strict intents, 11 languages + `unsupported`, per-intent thresholds (`close=0.85`, others `0.70`) |
| **Story Graph, Recall & Word Meaning** | `sarvam-105b` (`POST /v2/chat/completions`) | Strict `json_schema`, `reasoning_effort: null`, delta schema, no-spoiler prompts, retry-once, locked name overrides |
| **Translation Fallback** | `mayura:v1` (`POST /translate`) | Contextual fallback for `define_word` if `sarvam-105b` fails |
| **Streaming Voice Output** | `bulbul:v4-flash` (`POST /text-to-speech/stream`) | Streaming `audio/mpeg`, `enable_preprocessing: true`, per-language narration personas, `od-IN` for Odia |
| **BYOK Key Validation** | `/text-lid` | Lightweight live check before encrypting a user-provided key into the cookie vault |

### Application & Infrastructure Stack
| Layer | Technologies |
| :--- | :--- |
| **Frontend** | React, TypeScript, Vite, Vitest, `@chenglou/pretext` (live canvas layout), Web Audio `AudioWorklet` (`pcm-processor.js`), custom SVG layout engine (`mapLayout.ts`) |
| **Backend** | Python 3.12, FastAPI, Uvicorn (`--workers 1`), Pydantic v2, pooled `httpx.AsyncClient`, `websockets`, `cryptography` (Fernet AEAD), `python-dotenv` |
| **Performance & Cost Controls** | Client-side RMS speech gate (pre-roll + hangover), in-memory static TTS phrase cache, sliced context for `who_is` / `define_word`, delta `explain` schema, per-task `max_tokens`, 2-minute silence auto-sleep |
| **Security & Privacy** | Pure ASGI `SecurityHeadersMiddleware` (strict CSP, `X-Frame-Options: DENY`, `Permissions-Policy`), encrypted `HttpOnly; SameSite=Strict` BYOK cookie (`__Host-panna_key` in prod), WebSocket origin + per-IP/global rate limits, zero audio written to disk |
| **DevOps & CI** | Multi-stage `Dockerfile` (single container serving SPA + API + WS), `render.yaml` Render blueprint, GitHub Actions CI (`ruff`, `pytest`, `tsc`, `vitest`, `vite build`) |

---

## Supported Indian Languages

| Language | BCP-47 Code | Script | Language | BCP-47 Code | Script |
| :--- | :---: | :--- | :--- | :---: | :--- |
| **Hindi** | `hi-IN` | हिन्दी | **Malayalam** | `ml-IN` | മലയാളം |
| **Bengali** | `bn-IN` | বাংলা | **Marathi** | `mr-IN` | मराठी |
| **Gujarati** | `gu-IN` | ગુજરાતી | **Odia** | `od-IN`* | ଓଡ଼ିଆ |
| **Kannada** | `kn-IN` | ಕನ್ನಡ | **Punjabi** | `pa-IN` | ਪੰਜਾਬੀ |
| **Tamil** | `ta-IN` | தமிழ் | **Telugu** | `te-IN` | తెలుగు |
| **English** | `en-IN` | English | | | |

> \*Sarvam uses `od-IN` for Odia (rather than `or-IN`).

---

## Quick Start

### 1. Clone & Configure Environment
```bash
gh repo clone Parag-Y-26/panna
cd panna
cp backend/.env.example backend/.env
```
Add your `SARVAM_API_KEY` to `backend/.env` (or leave it blank to test **Ex Libris BYOK** onboarding directly in the browser).

### 2. Run the Backend (Terminal 1)
```bash
cd backend
python -m venv .venv

# Windows (PowerShell)
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000 --reload

# macOS / Linux
source .venv/bin/activate
pip install -r requirements.txt
uvicorn main:app --host 127.0.0.1 --port 8000 --reload
```

### 3. Run the Frontend (Terminal 2)
```bash
cd frontend
npm install
npm run dev
```
Open **`127.0.0.1:5173`**, tap the **पन्ना / Panna** cover, allow microphone access, and start reading aloud.

### 4. Single-Container Production Build (Docker)
```bash
docker build -t panna .
docker run -p 8000:8000 \
  -e SARVAM_API_KEY=your_sarvam_key \
  -e SESSION_SECRET=your_random_secret \
  panna
```
Open **`127.0.0.1:8000`**. FastAPI serves the compiled React SPA alongside `/api/*` and `/ws/stt` from a single container (`--workers 1` because sessions and rate-limit buckets are in-memory). A Render blueprint is included in [`render.yaml`](render.yaml).

---

## Testing & Verification

```bash
# Backend lint, unit tests (134 tests), and acceptance matrix
cd backend
pip install -r requirements-dev.txt
ruff check .
pytest tests/ -q
python test_acceptance.py     # Offline + live acceptance matrix
python smoke_test.py          # Verify .env + live Sarvam endpoints
python eval_prism.py          # 74-case intent eval (target >= 65/74, 0 false closes)

# Frontend typecheck & unit tests (145 tests)
cd ../frontend
npx tsc --noEmit
npm test
```

---

## Project Structure

```text
panna/
├── backend/
│   ├── main.py              # FastAPI app, WS /ws/stt, REST routes, rate limits & ASGI security headers
│   ├── config.py            # BYOK Fernet AEAD cookie vault & secret derivation
│   ├── sarvam_client.py     # Saaras v4 WS proxy, Prism, 105B, Mayura, Bulbul streaming TTS + cache
│   ├── story_engine.py      # No-spoiler story graph, character archival, recall & name locking
│   ├── schemas.py           # Strict Pydantic v2 request/response & JSON schema models
│   ├── eval_prism.py        # 74-case multilingual & adversarial intent benchmark
│   ├── test_acceptance.py   # End-to-end offline & live acceptance suite
│   └── tests/               # 134 pytest unit tests
├── frontend/
│   ├── public/
│   │   └── pcm-processor.js # AudioWorklet for 16 kHz mono linear16 PCM capture
│   └── src/
│       ├── components/      # BookCover, FlyleafSetup, PrintedPage, StoryMap, InkDot
│       ├── hooks/           # usePannaMachine (state machine), useAudioStream (WS + RMS gate)
│       └── lib/             # mapLayout, pretextLayout, partialText, speechGate, chapterStorage, nameUnderline
├── docs/                    # ARCHITECTURE.md, SYSTEM_DESIGN.md, DESIGN.md, DECISIONS.md, RULES.md
├── Dockerfile               # Multi-stage Node + Python 3.12 production container
└── render.yaml              # Render deployment blueprint
```

---

## Documentation

- [Architecture Overview](docs/ARCHITECTURE.md)
- [System Design](docs/SYSTEM_DESIGN.md)
- [Design Philosophy](docs/DESIGN.md)
- [Engineering Decisions](docs/DECISIONS.md)
- [Product Rules & Invariants](docs/RULES.md)
