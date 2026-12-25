# Panna (पन्ना) — Rules & Standards

## 1. Hard Invariants (Never Violate)
1. **Security & Privacy**: `SARVAM_API_KEY` lives ONLY in backend env vars (`.env`, gitignored). Never expose in frontend code, bundles, logs, or git. Never persist user audio to disk or browser storage.
2. **UI Minimalism**: Single printed page. Zero buttons, zero sidebars, zero split screens, zero chrome. One small ink dot shows state (`listening` / `thinking` / `speaking` / `paused` / `sleeping`). Big motion happens ONLY when switching between page and story map (including evidence flip during Q&A).
3. **No Spoilers**: Story map, summaries, chapter titles, recaps, and Q&A use ONLY text read aloud so far in that chapter. Never use outside knowledge of famous books.
4. **Language Rules**: Reading works in 22 Indian languages + English (`codemix`). Explanation defaults to Hindi (`hi-IN`). Supported explanation languages: `hi-IN`, `bn-IN`, `gu-IN`, `kn-IN`, `ml-IN`, `mr-IN`, `od-IN`, `pa-IN`, `ta-IN`, `te-IN`, `en-IN`. Story dialogue never changes the explanation language; only an explicit reader request does, and it persists until changed again. Use everyday spoken language in native script.
5. **Story Map Rules**: Merge aliases/pronouns into one circle; mark uncertain identities with `?`. Never invent relationships. Relationship labels are 1–3 words. Max 3 summary lines. Grow incrementally — never rebuild from scratch. Reader name corrections always win. (Note: the original 8-character cap was explicitly lifted — see `DECISIONS.md`.)
6. **Personal Book Index Only**: Chapters are solely the user's own read-aloud sessions saved in `localStorage`. No login, no pre-loaded book library, no photo scan, no plot diagram, no mobile app.
7. **On-Demand Q&A**: No compulsory quiz on close. Ask for question count when unspecified. Wrong answers flip to the printed page, highlight the exact evidence sentence, and explain aloud where the reader was wrong.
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
  - Story map invariants: alias merge preservation, locked reader name corrections winning, 1–3 word relationship label guard, max 3 summary lines, incremental growth without dropping IDs.
  - Language persistence & Odia `od-IN` mapping.
  - `localStorage` serialization, migration, corrupt-data recovery.
  - Q&A question-count parsing, clamping, and evidence sentence ID verification.
- Real API checks are opt-in scripts/tests gated behind `SARVAM_API_KEY`.
- Never mark a task `[x]` until tests, lint/typecheck, and build succeed.

## 5. Never-Do List
- Never silently fall back to mock data when `DEV_MOCK` is false.
- Never add buttons, dropdowns, modals, or nav bars to the UI.
- Never rebuild the story map from scratch or delete locked reader corrections.
- Never write audio bytes to disk or `localStorage`.
- Never trust LLM JSON without Pydantic validation and retry-once fallback.
- Never hardcode secrets or commit `.env`.
- Never use `or-IN` for Odia with Sarvam APIs — always `od-IN`.
