# Panna (पन्ना) — Design Document

> Read a story aloud in one language and understand it in yours.
> Entry: Sarvam Year-End Hackathon (Read More Books track).

## 1. Product Goal
Panna is a zero-button, voice-first web reading companion shaped like a single physical book. It helps people read stories aloud in a language they are less comfortable with and understand characters, events, and recall questions in their own everyday spoken language.

## 2. Users
- Readers reading novels, short stories, or articles aloud in English or any of 22 Indian languages (including mixed speech like Hinglish).
- Learners who want instant, spoiler-free story maps and oral Q&A in Hindi (default) or any of 10 Indian languages + English.

## 3. Core Experience Flow
1. **Closed Book Cover**: Warm cloth/paper book cover with title *पन्ना / Panna* and one quiet subtitle. A single tap opens the book and turns on the microphone and audio. (Mic stays off until tapped.)
2. **Text-Only Chapter Persistence (No Book Index)**: Sessions live in backend memory keyed by a per-tab `session_id`, and **text-only** chapter state (`finalLines` with `status === 'story'`, `storyGraph`, `lockedNameOverrides`, `explanationLanguage`) is saved in `localStorage` under `panna_chapter_v1`. On reopen, `POST /api/story/restore` rehydrates the session and Panna speaks a brief "Previously…" recap. **Never** store audio buffers, PCM frames, or blobs in `localStorage` or on disk; no `sessionStorage`/`IndexedDB`; no chapter index. Closing the book clears the saved state.
   - First visit: Shows a short printed preface with example spoken phrases and invites you to start reading.
3. **Printed Reading Page**: Spoken sentences appear live like ink on cotton paper, with automatic language detection. Nothing else is on screen except one small vermilion ink dot showing state.
4. **Voice Intent Understanding**: After each finished sentence, Sarvam Prism classifies it with no fixed command words needed ("Panna" is optional). Sentences appear as spoken; if Prism classifies one as a request, it softly fades off the page.
5. **Story Map View**: Asking for an explanation transitions the single page (the only big motion) into a custom SVG story map:
   - Characters as hand-drawn ink circles (aliases and pronouns merged; uncertain identities marked `?`).
   - Hand-drawn relationship lines with 1–3 word labels (never invented).
   - Key events listed down the margin.
   - Short summary (max 3 lines) in the reader's explanation language.
   - Panna speaks the explanation aloud. **Stays on the story map until the reader asks via voice to return to reading.**
6. **Close-Book Recall Flow (3 Questions)**:
   - Asking to stop/close triggers a spoken confirmation first (`CONFIRM_CLOSE`). Declining returns to reading with zero state loss.
   - Once confirmed, Panna enters `RECALL`: `sarvam-105b` generates **3 short spoiler-free recall questions** strictly from `read_paragraphs`, speaks each question, listens to the answer, and gives warm 1-sentence feedback.
   - After the 3rd question, the book closes back to the cover.
7. **Sleep**:
   - 2 minutes of silence puts Panna to sleep (pauses mic stream to save credits). A single tap on the page wakes it.

## 4. Features
### In Scope (v1)
- Closed cover + tap-to-enable audio/mic.
- Text-only `localStorage` chapter persistence (`panna_chapter_v1`) + `/api/story/restore` rehydration with a spoken "Previously…" recap (zero audio storage; per-tab `session_id`).
- Live transcription with automatic language detection (`language_code=auto`, `mode=codemix`, dynamic `keyterms`).
- Zero-button voice intent routing across English, 10 Indian languages, and Hinglish.
- Incremental custom SVG story map (max 8 active characters; aliases merged; `?` for uncertain; 1–3 word labels; margin events; max 3 summary lines).
- Spoken explanations in 11 languages (`hi-IN` default, `bn-IN`, `gu-IN`, `kn-IN`, `ml-IN`, `mr-IN`, `od-IN`, `pa-IN`, `ta-IN`, `te-IN`, `en-IN`).
- "Who is this?" (highlights circle + speaks summary of that character) and voice name correction (reader always wins).
- Pause / Resume reading by voice.
- Close-book confirmation followed by a 3-question spoiler-free recall flow.
- Tap to interrupt while Panna speaks; hidden `Space` key shortcut triggers Explain for noisy demos.

### Deferred Backlog (After Core Passes Checks)
- Word meanings on request.
- Pretext name-lifting (names rising out of the page while text flows around them).

### Out of Scope
- Login / accounts.
- Pre-loaded book library or external story databases.
- Photo / OCR scanning.
- Plot diagram / story arc chart.
- Mobile native app.

## 5. UI/UX Rules (Hard Invariants)
- **Single printed page**: Zero buttons, zero sidebars, zero split screens, zero chrome, zero toolbars.
- **One ink dot**: Small circle in the upper/quiet margin communicates state:
  - `listening`: gentle steady warm pulse (vermilion `#B54230`, low opacity breathing).
  - `thinking`: slow ink ripple / subtle double pulse (vermilion `#B54230`, medium opacity).
  - `speaking`: soft rhythmic cadence pulse (vermilion `#B54230`, crisp).
  - `sleeping`: tiny resting charcoal dot (`#7A7269`, static).
  - `paused`: hollow charcoal ring (static, muted).
- **Motion budget**: Big motion happens **only** when transitioning between the printed page and the story map (including flipping back to the page to show Q&A evidence). Everything else is quiet ink fades.
- **No Spoilers**: Story map, summaries, recaps, chapter titles, and Q&A use **only** text read aloud so far in that chapter.
- **Language Persistence**: Story dialogue never changes the explanation language; only an explicit reader request does, and it persists across chapters until changed again. Unsupported languages are politely declined aloud while keeping the current language.

## 6. Visual Style & Tokens
**Aesthetic**: Warm literary printed book.

| Token | Value | Use |
| --- | --- | --- |
| Paper Surface | `#FAF5EB` | Full-viewport cotton book page |
| Paper Vignette | `#F1E8D7` | Subtle inner page edge / fold shadow |
| Cover Cloth | `#2B2521` | Closed book cover with debossed cream foil |
| Cover Foil | `#EDE3D2` | Title & preface text on closed cover |
| Iron-Gall Ink | `#1E1A16` | Primary printed text, character circles, lines |
| Muted Ink | `#6A6157` | Margin timestamps/chapter numbers, secondary labels |
| Hairline Rule | `#D8CEBE` | Quiet printed dividers (cover/index rules, margin rule) |
| Vermilion Accent | `#B54230` | Single state ink dot, active highlight, `?` badge |
| Evidence Wash | `rgba(181, 66, 48, 0.14)` | Highlight behind exact evidence sentence on wrong Q&A answer |
| Uncertain Ink | `#8C7E70` | Dashed outline for uncertain `?` character nodes |

### Typography
- Primary Latin serif: `Literata` (fallback `Georgia`, serif) for printed body & headings.
- Indic scripts (loaded via Google Fonts with graceful local fallback):
  - Devanagari (Hindi, Marathi): `Noto Serif Devanagari`
  - Bengali: `Noto Serif Bengali`
  - Gujarati: `Noto Serif Gujarati`
  - Gurmukhi (Punjabi): `Noto Serif Gurmukhi`
  - Kannada: `Noto Serif Kannada`
  - Malayalam: `Noto Serif Malayalam`
  - Odia: `Noto Serif Oriya`
  - Tamil: `Noto Serif Tamil`
  - Telugu: `Noto Serif Telugu`
- Body size: comfortable literary measure (`max-width: 62ch`), generous line-height (`1.75`).

## 7. Key Components
1. `BookCover`: Closed cover view; single click/tap opens book and unlocks browser `AudioContext` + mic permission.
2. `PageIndex`: Printed Table of Contents showing each page's number, opening snippet (or "Blank page"), line count, and timestamp, with tap-to-open, "New page", and "Return to active page" actions.
3. `PrintedPage`: Running prose of the active chapter with live interim transcript, fading request lines, and vermilion evidence wash during wrong Q&A answers.
4. `StoryMapCanvas`: Custom SVG canvas with hand-drawn organic ink circles/connectors (seeded deterministic wobble so shapes never jitter across updates), edge labels (1–3 words), margin events list, and <=3-line summary block.
5. `InkDot`: Single minimal state indicator (listening / thinking / speaking / paused / sleeping).

## 8. Assumptions (Documented)
- Local development only right now; deployment target will be selected closer to 27 Dec 2026.
- Default TTS voice is a calm, clear `bulbul:v4-flash` persona at `pace=0.95` for comprehension (configurable in backend `.env`).
- Story Map character cap ("max 8 visible") was intentionally lifted to "simply add to diagram" with gentle auto-scaling/spacing so no characters disappear (see `DECISIONS.md`).
- When a reader asks for more Q&A questions than read text reasonably supports, Panna caps gently (e.g., max 10) or adapts to available sentences without inventing spoilers.
