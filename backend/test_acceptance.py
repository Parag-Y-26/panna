"""Automated acceptance & smoke suite for Panna (Phase 5).

Usage:
    cd backend
    .\\.venv\\Scripts\\python.exe test_acceptance.py

Honesty rule:
- Offline structural, invariant, resilience, and security checks run always.
- Live Sarvam API checks (eval_prism >= 65/74, 11-language story JSON & Bulbul TTS,
  3-paragraph live merge, Tamil redraw) run ONLY when SARVAM_API_KEY is set in backend/.env.
  When the key is missing, those rows print SKIP/PENDING — never a fabricated PASS.
"""

from __future__ import annotations

import asyncio
import base64
import io
import json
import re
import subprocess
import time
import typing
import wave
from dataclasses import dataclass
from pathlib import Path
from unittest.mock import patch

import eval_prism
import httpx
import main as backend_main
import sarvam_client
from fastapi.testclient import TestClient
from sarvamai.text_to_speech.client import TextToSpeechClient
from schemas import (
    ExplanationLanguage,
    LlmStoryPatch,
    LlmTranslatedCharacter,
    LlmTranslatedGraph,
    LlmTranslatedRelationship,
    StoryCharacter,
    StoryRelationship,
    StoryStateResponse,
)
from starlette.websockets import WebSocketDisconnect
from story_engine import (
    MAX_ALL_CHARACTERS,
    MAX_ALL_EVENTS,
    MAX_READ_PARAGRAPHS,
    MAX_SESSION_TEXT_CHARS,
    MAX_SESSIONS,
    RECALL_FALLBACK_FEEDBACK,
    SESSION_TTL_SECONDS,
    SUPPORTED_LANGUAGE_LABELS,
    ReadSentence,
    SessionLimitExceededError,
    StoryEngine,
    _apply_text_overrides,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
FRONTEND_DIR = REPO_ROOT / "frontend"
FRONTEND_DIST = FRONTEND_DIR / "dist"
BACKEND_DIR = Path(__file__).resolve().parent

ALL_11_LANGUAGES: tuple[ExplanationLanguage, ...] = (
    "hi-IN",
    "bn-IN",
    "gu-IN",
    "kn-IN",
    "ml-IN",
    "mr-IN",
    "od-IN",
    "pa-IN",
    "ta-IN",
    "te-IN",
    "en-IN",
)

AUDIO_EXTENSIONS = {".wav", ".mp3", ".pcm", ".ogg", ".webm", ".flac", ".m4a"}
SECRET_PATTERNS = (
    re.compile(r"SARVAM_API_KEY"),
    re.compile(r"api-subscription-key", re.IGNORECASE),
    re.compile(r"sk_[A-Za-z0-9_-]{20,}"),
)


@dataclass
class CheckResult:
    criterion: str
    mode: str  # "offline" | "live"
    status: str  # "PASS" | "FAIL" | "PENDING"
    detail: str


def _make_sample_wav() -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(16000)
        wav_file.writeframes(b"\x00\x00" * 160)
    return buf.getvalue()


def _check_security_and_no_audio(api_key: str | None) -> CheckResult:
    issues: list[str] = []

    if not FRONTEND_DIST.is_dir():
        issues.append("frontend/dist missing (run `npm run build` in frontend/)")
    else:
        for file_path in FRONTEND_DIST.rglob("*"):
            if not file_path.is_file():
                continue
            if file_path.suffix.lower() in AUDIO_EXTENSIONS:
                issues.append(f"audio file in frontend/dist: {file_path.name}")
                continue
            text = file_path.read_text(encoding="utf-8", errors="ignore")
            for pattern in SECRET_PATTERNS:
                if pattern.search(text):
                    issues.append(f"secret marker {pattern.pattern} in {file_path.relative_to(REPO_ROOT)}")
            if api_key and len(api_key) >= 8 and api_key in text:
                issues.append(f"API key value leaked in {file_path.relative_to(REPO_ROOT)}")

    # Check frontend sources for secrets, audio storage, or <button> violations.
    src_dir = FRONTEND_DIR / "src"
    for file_path in src_dir.rglob("*"):
        if not file_path.is_file() or file_path.suffix not in {".ts", ".tsx", ".css"}:
            continue
        text = file_path.read_text(encoding="utf-8", errors="ignore")
        for pattern in SECRET_PATTERNS:
            if pattern.search(text):
                issues.append(f"secret marker in {file_path.relative_to(REPO_ROOT)}")
        if "<button" in text.lower() and ".test." not in file_path.name:
            issues.append(f"<button> element found in {file_path.relative_to(REPO_ROOT)}")
        # Text-only localStorage persistence is allowed (chapterStorage.ts); audio/blob
        # persistence and other browser storage are forbidden everywhere.
        # Test files and the Vitest DOM shim may reference localStorage for setup/assertions.
        is_test_or_shim = ".test." in file_path.name or file_path.name == "setup.ts"
        for storage_tok in ("sessionStorage", "indexedDB"):
            if storage_tok in text and not is_test_or_shim:
                issues.append(f"{storage_tok} found in {file_path.relative_to(REPO_ROOT)}")
        if (
            "localStorage" in text
            and file_path.name not in ("chapterStorage.ts", "chapterStorage.test.ts")
            and not is_test_or_shim
        ):
            issues.append(f"localStorage outside chapterStorage.ts in {file_path.relative_to(REPO_ROOT)}")
        if file_path.name == "chapterStorage.ts":
            # Strip comments so prose like "never stores audio" doesn't trip the scan.
            code_only = re.sub(r"//.*?$|/\*.*?\*/", "", text, flags=re.MULTILINE | re.DOTALL)
            if any(tok in code_only for tok in ("AudioBuffer", "Blob(", "ArrayBuffer", "PCM")):
                issues.append(f"audio/blob persistence token in {file_path.relative_to(REPO_ROOT)}")
            # Only the two versioned keys are permitted; never store an API key.
            for key_match in re.findall(r"localStorage\.setItem\(\s*([^,]+),", code_only):
                if "KEY" not in key_match and "panna_" not in key_match:
                    issues.append(f"unexpected localStorage key in {file_path.relative_to(REPO_ROOT)}")
            if re.search(r"api_key|apiKey|SARVAM_API_KEY", code_only):
                issues.append("API key reference in chapterStorage.ts")

    # Check backend/ & repo root (excluding .venv and node_modules) for stray audio files.
    for base in (BACKEND_DIR, FRONTEND_DIR / "src", FRONTEND_DIR / "public"):
        if not base.is_dir():
            continue
        for file_path in base.rglob("*"):
            rel_parts = set(file_path.relative_to(REPO_ROOT).parts)
            if ".venv" in rel_parts or "node_modules" in rel_parts:
                continue
            if file_path.is_file() and file_path.suffix.lower() in AUDIO_EXTENSIONS:
                issues.append(f"audio file found on disk: {file_path.relative_to(REPO_ROOT)}")

    # Check git-tracked files if inside a git repository.
    git_dir = REPO_ROOT / ".git"
    if git_dir.exists():
        try:
            proc = subprocess.run(
                ["git", "ls-files"],
                cwd=str(REPO_ROOT),
                capture_output=True,
                text=True,
                check=False,
            )
            tracked = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
            for rel in tracked:
                name = Path(rel).name
                if name == ".env" or (name.startswith(".env.") and name != ".env.example"):
                    issues.append(f"tracked .env file: {rel}")
                if Path(rel).suffix.lower() in AUDIO_EXTENSIONS:
                    issues.append(f"tracked audio file: {rel}")
        except OSError as exc:
            issues.append(f"git ls-files failed: {exc}")

    if issues:
        return CheckResult("Security & zero-audio audit", "offline", "FAIL", "; ".join(issues[:4]))
    git_note = "git checked" if git_dir.exists() else "no .git repo yet"
    return CheckResult(
        "Security & zero-audio audit",
        "offline",
        "PASS",
        f"dist/src clean, 0 audio files, 0 <button>, 0 browser audio storage ({git_note})",
    )


async def _check_3_paragraphs_offline() -> CheckResult:
    engine = StoryEngine()
    sid = "accept-3p"

    async def p1(sys_p: str, usr: str, name: str, schema: dict, model: type, **kwargs):
        assert "NO-SPOILER" in sys_p
        return LlmStoryPatch(
            upsert_characters=[
                StoryCharacter(
                    id="c1",
                    canonical_name="Ravi",
                    aliases=["the boy"],
                    uncertain=False,
                    short_bio="Carries a lantern",
                )
            ],
            add_relationships=[],
            add_events=["Ravi entered the lane"],
            summary_lines=["रवि गली में गया।"],
        )

    async def p2(sys_p: str, usr: str, name: str, schema: dict, model: type, **kwargs):
        return LlmStoryPatch(
            upsert_characters=[
                StoryCharacter(
                    id="dup_ravi",
                    canonical_name="Ravi",
                    aliases=["he", "the boy"],
                    uncertain=False,
                    short_bio="Met Meera",
                ),
                StoryCharacter(
                    id="c2",
                    canonical_name="Meera",
                    aliases=["she"],
                    uncertain=False,
                    short_bio="At the gate",
                ),
            ],
            add_relationships=[
                StoryRelationship(**{"from": "dup_ravi", "to": "c2", "label": "met at gate"})
            ],
            add_events=["Ravi met Meera"],
            summary_lines=["रवि मीरा से मिला।"],
        )

    async def p3(sys_p: str, usr: str, name: str, schema: dict, model: type, **kwargs):
        return LlmStoryPatch(
            upsert_characters=[
                StoryCharacter(
                    id="c1",
                    canonical_name="Ravi",
                    aliases=["he", "the young boy"],
                    uncertain=False,
                    short_bio="Handed the key",
                ),
                StoryCharacter(
                    id="c2",
                    canonical_name="Meera",
                    aliases=["she"],
                    uncertain=False,
                    short_bio="Took the key",
                ),
            ],
            add_relationships=[
                StoryRelationship(**{"from": "c1", "to": "c2", "label": "gave brass key"})
            ],
            add_events=["Ravi handed key"],
            summary_lines=["रवि ने चाबी दी।"],
        )

    r1 = await engine.explain(sid, p1, new_text="Ravi entered the dark lane with a lantern.")
    r2 = await engine.explain(sid, p2, new_text="He met Meera. She waited at the gate.")
    r3 = await engine.explain(sid, p3, new_text="The young boy gave her the brass key.")

    ids1 = {c.id for c in r1.story_graph.characters}
    ids2 = {c.id for c in r2.story_graph.characters}
    ids3 = {c.id for c in r3.story_graph.characters}
    ok = ids1 == {"c1"} and ids2 == {"c1", "c2"} and ids3 == {"c1", "c2"}
    return CheckResult(
        "3 paragraphs merge without duplicates",
        "offline",
        "PASS" if ok else "FAIL",
        f"IDs p1={sorted(ids1)}, p2={sorted(ids2)}, p3={sorted(ids3)}",
    )


async def _check_dialogue_and_language_offline() -> CheckResult:
    engine = StoryEngine()
    sid = "accept-lang"

    async def llm_hi(sys_p: str, usr: str, name: str, schema: dict, model: type, **kwargs):
        return LlmStoryPatch(
            upsert_characters=[
                StoryCharacter(id="c1", canonical_name="Ravi", aliases=[], uncertain=False, short_bio="लड़का"),
                StoryCharacter(id="c2", canonical_name="Meera", aliases=[], uncertain=False, short_bio="दोस्त"),
            ],
            add_relationships=[StoryRelationship(**{"from": "c1", "to": "c2", "label": "मदद की"})],
            add_events=["रवि ने मदद की"],
            summary_lines=["रवि ने मीरा की मदद की।"],
        )

    await engine.explain(sid, llm_hi, new_text='"Please explain in English," said Ravi.')
    if engine.get_session(sid).explanation_language != "hi-IN":
        return CheckResult(
            "Dialogue never switches language",
            "offline",
            "FAIL",
            "explanation_language mutated on story dialogue",
        )

    # Check Tamil redraw preserves exact character IDs and edge pairs.
    async def llm_ta(sys_p: str, usr: str, name: str, schema: dict, model: type, **kwargs):
        return LlmTranslatedGraph(
            upsert_characters=[
                LlmTranslatedCharacter(id="c1", short_bio="சிறுவன்"),
                LlmTranslatedCharacter(id="c2", short_bio="தோழி"),
            ],
            add_relationships=[
                LlmTranslatedRelationship(**{"from": "c1", "to": "c2", "label": "உதவி செய்தான்"})
            ],
            add_events=["ரவி உதவி செய்தான்"],
            summary_lines=["ரவி மீராவுக்கு உதவினான்."],
        )

    r_ta = await engine.change_language(sid, "ta-IN", llm_ta)
    same_ids = {c.id for c in r_ta.story_graph.characters} == {"c1", "c2"}
    same_edges = {(r.source, r.target) for r in r_ta.story_graph.relationships} == {("c1", "c2")}
    tamil_present = any("\u0b80" <= ch <= "\u0bff" for ch in " ".join(r_ta.story_graph.summary_lines))
    ok = same_ids and same_edges and tamil_present and r_ta.explanation_language == "ta-IN"
    return CheckResult(
        "Tamil redraw preserves IDs/links & script",
        "offline",
        "PASS" if ok else "FAIL",
        f"ids_ok={same_ids}, edges_ok={same_edges}, tamil_script={tamil_present}",
    )


async def _check_11_langs_contract_offline() -> CheckResult:
    assert set(SUPPORTED_LANGUAGE_LABELS.keys()) == set(ALL_11_LANGUAGES)
    speaker_ann = typing.get_type_hints(TextToSpeechClient.convert)["speaker"]
    allowed_speakers: set[str] = set()
    for arg in typing.get_args(speaker_ann):
        allowed_speakers.update(typing.get_args(arg))

    sample_wav = _make_sample_wav()
    seen_langs: list[str] = []

    async def mock_tts(self, url, headers=None, json=None):
        seen_langs.append(json["language_code"])
        assert json["speaker"] in allowed_speakers
        assert json["model"] == "bulbul:v4-flash"
        return httpx.Response(200, json={"audios": [base64.b64encode(sample_wav).decode("ascii")]})

    with patch.object(httpx.AsyncClient, "post", mock_tts):
        for lang in ALL_11_LANGUAGES:
            out = await sarvam_client.synthesize_speech(
                api_key="contract-test",
                text="Test",
                language_code=lang,
            )
            assert len(out) > 44

    ok = seen_langs == list(ALL_11_LANGUAGES)
    return CheckResult(
        "10 Indian + English TTS/schema contract",
        "offline",
        "PASS" if ok else "FAIL",
        "11/11 languages & speakers verified (Odia=od-IN)",
    )


async def _check_resilience_offline() -> CheckResult:
    engine = StoryEngine()
    sid = "accept-resilience"

    async def seed(sys_p: str, usr: str, name: str, schema: dict, model: type, **kwargs):
        return LlmStoryPatch(
            upsert_characters=[StoryCharacter(id="c1", canonical_name="Ravi", aliases=[], uncertain=False, short_bio="Boy")],
            add_relationships=[],
            add_events=["Start"],
            summary_lines=["शुरुआत।"],
        )

    await engine.explain(sid, seed, new_text="Ravi began his walk.")
    attempts = {"n": 0}

    async def bad_json_post(self, url, headers=None, json=None):
        attempts["n"] += 1
        return httpx.Response(200, json={"choices": [{"message": {"content": "{broken"}}]})

    async def failing_llm(sys_p: str, usr: str, name: str, schema: dict, model: type, **kwargs):
        return await sarvam_client.call_sarvam_105b_json(
            api_key="test",
            system_prompt=sys_p,
            user_prompt=usr,
            schema_name=name,
            json_schema=schema,
            response_model=model,
        )

    with patch.object(httpx.AsyncClient, "post", bad_json_post):
        rec = await engine.explain(sid, failing_llm, new_text="Then rain began.")

    ok = (
        attempts["n"] == 2
        and rec.recovered_from_error
        and [c.id for c in rec.story_graph.characters] == ["c1"]
        and rec.story_graph.summary_lines == ["शुरुआत।"]
    )
    return CheckResult(
        "LLM failure retry-once keeps old map",
        "offline",
        "PASS" if ok else "FAIL",
        f"attempts={attempts['n']}, recovered={rec.recovered_from_error}, chars_kept={len(rec.story_graph.characters)}",
    )


async def _check_unknown_session_no_alloc() -> CheckResult:
    backend_main.story_engine._sessions.clear()
    client = TestClient(backend_main.app)
    unknown_id = "unknown-session-0001"
    unsup_id = "unknown-unsup-0001"
    pop_id = "session-to-pop-0001"

    before = len(backend_main.story_engine._sessions)
    r_state = client.get("/api/story/state", headers={"X-Panna-Session-Id": unknown_id})
    StoryStateResponse.model_validate(r_state.json())
    after_state = len(backend_main.story_engine._sessions)

    r_unsup = client.post(
        "/api/story/language",
        json={"session_id": unsup_id, "explanation_language": "fr-FR"},
    )
    after_unsup = len(backend_main.story_engine._sessions)

    # Verify reset with keep_language=False pops an existing session instead of keeping an empty shell.
    await backend_main.story_engine.append_paragraph(pop_id, "Ravi walked.")
    assert pop_id in backend_main.story_engine._sessions
    r_reset = client.post("/api/story/reset", json={"session_id": pop_id, "keep_language": False})
    after_reset_pop = (
        pop_id not in backend_main.story_engine._sessions
        and len(backend_main.story_engine._sessions) == 0
    )

    # Verify reset with keep_language=True preserves language and refreshes last_accessed on live session.
    eng = StoryEngine()
    sess = eng.get_session("keep-me")
    sess.explanation_language = "ta-IN"
    sess.read_sentences.append(ReadSentence(id="s1", text="One line."))
    old_ts = time.monotonic() - 120.0
    sess.last_accessed = old_ts
    await eng.reset_session_preserve_language("keep-me", keep_language=True)
    refreshed = eng._sessions["keep-me"]
    reset_keep_ok = (
        refreshed.explanation_language == "ta-IN"
        and refreshed.read_paragraphs == []
        and refreshed.last_accessed > old_ts
    )

    # Verify reset on a TTL-expired session pops it rather than resurrecting stale state.
    expired_sess = eng.get_session("expired-reset")
    expired_sess.last_accessed = time.monotonic() - (SESSION_TTL_SECONDS + 10.0)
    await eng.reset_session_preserve_language("expired-reset", keep_language=True)
    expired_popped_ok = "expired-reset" not in eng._sessions

    ok = (
        r_state.status_code == 200
        and r_state.json()["session_id"] == unknown_id
        and before == 0
        and after_state == 0
        and r_unsup.status_code == 200
        and r_unsup.json()["supported"] is False
        and after_unsup == 0
        and r_reset.status_code == 200
        and after_reset_pop
        and reset_keep_ok
        and expired_popped_ok
    )
    return CheckResult(
        "Unknown GET/reset avoids session leak",
        "offline",
        "PASS" if ok else "FAIL",
        (
            f"state={after_state}, unsup={after_unsup}, pop_ok={after_reset_pop}, "
            f"keep_ok={reset_keep_ok}, expired_pop_ok={expired_popped_ok}"
        ),
    )


def _check_session_lru_and_ttl_eviction() -> CheckResult:
    eng = StoryEngine()
    base_time = 10_000.0

    with patch("story_engine.time.monotonic", return_value=base_time):
        for idx in range(MAX_SESSIONS):
            sess = eng.get_session(f"s{idx}")
            # Give deterministic ascending access timestamps so s0 is oldest initially.
            sess.last_accessed = base_time + idx * 0.001

    # Refresh s0 so s1 becomes the true LRU entry.
    with patch("story_engine.time.monotonic", return_value=base_time + 10.0):
        assert eng.peek_session("s0") is not None

    with patch("story_engine.time.monotonic", return_value=base_time + 11.0):
        for idx in range(MAX_SESSIONS, MAX_SESSIONS + 25):
            eng.get_session(f"s{idx}")

    lru_cap_ok = len(eng._sessions) == MAX_SESSIONS
    s0_kept = "s0" in eng._sessions
    s1_evicted = "s1" not in eng._sessions

    # TTL eviction removes sessions idle longer than SESSION_TTL_SECONDS.
    with patch("story_engine.time.monotonic", return_value=base_time + SESSION_TTL_SECONDS + 20.0):
        stale_peek = eng.peek_session("s0")
        eng._evict_stale_sessions()
    ttl_ok = stale_peek is None and len(eng._sessions) == 0

    ok = lru_cap_ok and s0_kept and s1_evicted and ttl_ok
    return CheckResult(
        "Session LRU & TTL eviction bounds",
        "offline",
        "PASS" if ok else "FAIL",
        f"cap_ok={lru_cap_ok} ({MAX_SESSIONS}), s0_kept={s0_kept}, s1_evicted={s1_evicted}, ttl_ok={ttl_ok}",
    )


async def _check_per_session_caps_and_http_413() -> CheckResult:
    eng = StoryEngine()

    # 1. Paragraph count cap (200) on append_paragraph & explain.
    for idx in range(MAX_READ_PARAGRAPHS):
        await eng.append_paragraph("p-cap", f"Line {idx}")
    para_append_rejected = False
    try:
        await eng.append_paragraph("p-cap", "One too many")
    except SessionLimitExceededError:
        para_append_rejected = True

    async def dummy_llm(sys_p: str, usr: str, name: str, schema: dict, model: type, **kwargs):
        raise AssertionError("LLM must not be called after transcript cap rejection")

    para_explain_rejected = False
    prev_lang = eng.get_session("p-cap").explanation_language
    try:
        await eng.explain("p-cap", dummy_llm, new_text="Overflow line", explanation_language="ta-IN")
    except SessionLimitExceededError:
        para_explain_rejected = True
    no_corrupt_para = (
        len(eng.get_session("p-cap").read_paragraphs) == MAX_READ_PARAGRAPHS
        and eng.get_session("p-cap").explanation_language == prev_lang
    )

    # 2. Total character cap (64_000) on append_paragraph & explain.
    chunk = "a" * 3200
    for _ in range(MAX_SESSION_TEXT_CHARS // 3200):
        await eng.append_paragraph("c-cap", chunk)
    char_append_rejected = False
    try:
        await eng.append_paragraph("c-cap", "x")
    except SessionLimitExceededError:
        char_append_rejected = True
    char_explain_rejected = False
    try:
        await eng.explain("c-cap", dummy_llm, new_text="x")
    except SessionLimitExceededError:
        char_explain_rejected = True
    no_corrupt_char = eng.get_session("c-cap").total_text_chars() <= MAX_SESSION_TEXT_CHARS

    # 3. HTTP 413 mapping via FastAPI TestClient.
    backend_main.story_engine._sessions.clear()
    http_cap_id = "http-cap-session-001"
    for idx in range(MAX_READ_PARAGRAPHS):
        await backend_main.story_engine.append_paragraph(http_cap_id, f"P{idx}")
    client = TestClient(backend_main.app)
    r_413_para = client.post("/api/story/paragraph", json={"session_id": http_cap_id, "text": "Extra"})
    with patch.object(
        backend_main,
        "load_settings",
        return_value=sarvam_client.BackendSettings(
            sarvam_api_key="test-key",
            sarvam_stt_model="saaras:v4",
            sarvam_prism_model="sarvam-prism",
            sarvam_llm_model="sarvam-105b",
            intent_confidence_threshold=0.7,
            cors_origins=["http://localhost:5173"],
            sleep_timeout_seconds=120,
            env_file_exists=False,
        ),
    ):
        r_413_explain = client.post(
            "/api/story/explain",
            json={"session_id": http_cap_id, "new_text": "Extra"},
        )
    backend_main.story_engine._sessions.clear()

    # 4. Event & character caps in apply_patch (locked character preserved, dangling edges cleaned).
    sess = eng.get_session("graph-cap")
    locked_char = StoryCharacter(id="c1", canonical_name="Raavi", aliases=[], uncertain=False, short_bio="Hero")
    sess.all_characters["c1"] = locked_char
    sess.locked_character_ids.add("c1")
    sess.character_recency["c1"] = 0
    many_chars = [
        StoryCharacter(id=f"c{i}", canonical_name=f"Villager{i}", aliases=[], uncertain=False, short_bio="Extra")
        for i in range(2, MAX_ALL_CHARACTERS + 15)
    ]
    many_events = [f"Event {i}" for i in range(MAX_ALL_EVENTS + 30)]
    many_rels = [StoryRelationship(**{"from": "c2", "to": "c1", "label": "greeted"})]
    eng.apply_patch(
        sess,
        LlmStoryPatch(upsert_characters=many_chars, add_relationships=many_rels, add_events=many_events, summary_lines=["ok"]),
    )
    events_cap_ok = len(sess.all_events) == MAX_ALL_EVENTS and sess.all_events[-1] == f"Event {MAX_ALL_EVENTS + 29}"
    chars_cap_ok = len(sess.all_characters) == MAX_ALL_CHARACTERS and "c1" in sess.all_characters
    dangling_clean_ok = ("c2", "c1") not in sess.all_relationships  # c2 was oldest non-locked -> evicted

    ok = (
        para_append_rejected
        and para_explain_rejected
        and no_corrupt_para
        and char_append_rejected
        and char_explain_rejected
        and no_corrupt_char
        and r_413_para.status_code == 413
        and r_413_explain.status_code == 413
        and events_cap_ok
        and chars_cap_ok
        and dangling_clean_ok
    )
    return CheckResult(
        "Per-session & prompt caps (HTTP 413)",
        "offline",
        "PASS" if ok else "FAIL",
        (
            f"para_413={r_413_para.status_code}, explain_413={r_413_explain.status_code}, "
            f"add_events={len(sess.all_events)}/{MAX_ALL_EVENTS}, chars={len(sess.all_characters)}/{MAX_ALL_CHARACTERS}"
        ),
    )


def _check_regex_override_backslash_safety() -> CheckResult:
    out_1 = _apply_text_overrides("Ravi met Meera near the gate.", {"ravi": r"Ra\1vi", "meera": r"\g<0>a"})
    expected_ok = out_1 == r"Ra\1vi met \g<0>a near the gate."

    eng = StoryEngine()
    sess = eng.get_session("regex-safe")
    sess.all_characters["c1"] = StoryCharacter(
        id="c1",
        canonical_name="Ravi",
        aliases=[],
        uncertain=False,
        short_bio="Ravi carried a lamp.",
    )
    sess.all_events.append("Ravi opened the door.")
    sess.rebuild_active_graph(summary_lines=["Ravi arrived."])
    graph = eng.apply_name_override(sess, "Ravi", r"Ra\1\g<0>vi")

    override_ok = (
        graph.characters[0].canonical_name == r"Ra\1\g<0>vi"
        and graph.characters[0].short_bio == r"Ra\1\g<0>vi carried a lamp."
        and graph.events == [r"Ra\1\g<0>vi opened the door."]
        and graph.summary_lines == [r"Ra\1\g<0>vi arrived."]
    )
    ok = expected_ok and override_ok
    return CheckResult(
        "Regex override handles \\1 and \\g<0>",
        "offline",
        "PASS" if ok else "FAIL",
        f"direct_ok={expected_ok}, override_ok={override_ok}",
    )


def _check_http_rate_limit_and_proxy_trust() -> CheckResult:
    # 1. Verify Dockerfile uses exec uvicorn (PID 1 SIGTERM), non-root user, and restricted proxy IPs.
    dockerfile_text = (REPO_ROOT / "Dockerfile").read_text(encoding="utf-8")
    docker_ok = (
        "exec uvicorn main:app" in dockerfile_text
        and "USER panna" in dockerfile_text
        and '--forwarded-allow-ips=\\"${FORWARDED_ALLOW_IPS:-127.0.0.1}\\"' in dockerfile_text
        and "--forwarded-allow-ips='*'" not in dockerfile_text
        and '--forwarded-allow-ips=\\"*\\"' not in dockerfile_text
        and '--forwarded-allow-ips="*"' not in dockerfile_text
    )
    render_text = (REPO_ROOT / "render.yaml").read_text(encoding="utf-8")
    render_ok = "10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,127.0.0.1" in render_text

    # 2. Verify _get_client_ip ignores spoofed X-Forwarded-For and relies on client.host.
    class _FakeClient:
        host = "198.51.100.42"

    class _FakeReq:
        client = _FakeClient()
        headers: typing.ClassVar[dict[str, str]] = {"x-forwarded-for": "1.2.3.4"}

    ip_ok = backend_main._get_client_ip(_FakeReq()) == "198.51.100.42"  # type: ignore[arg-type]

    # 3. Verify HTTP 429 + Retry-After on LLM, TTS, and paragraph endpoints.
    backend_main.rate_limiter.reset()
    client = TestClient(backend_main.app)
    tight_settings = sarvam_client.BackendSettings(
        sarvam_api_key=None,
        sarvam_stt_model="saaras:v4",
        sarvam_prism_model="sarvam-prism",
        sarvam_llm_model="sarvam-105b",
        intent_confidence_threshold=0.7,
        cors_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        sleep_timeout_seconds=120,
        env_file_exists=False,
        rate_limit_llm_per_ip=2,
        rate_limit_llm_global=10,
        rate_limit_tts_per_ip=2,
        rate_limit_tts_global=10,
        rate_limit_paragraph_per_ip=2,
    )
    with patch.object(backend_main, "load_settings", return_value=tight_settings):
        # First 2 pass rate limit (hit 503 missing_api_key); 3rd returns 429 + Retry-After.
        rl_sid = "rate-limit-sess-0001"
        r1 = client.post("/api/intent", json={"session_id": rl_sid, "current_sentence": "Hello."})
        r2 = client.post("/api/intent", json={"session_id": rl_sid, "current_sentence": "World."})
        r3 = client.post("/api/intent", json={"session_id": rl_sid, "current_sentence": "Blocked."})
        llm_429_ok = (
            r1.status_code == 503
            and r2.status_code == 503
            and r3.status_code == 429
            and r3.json()["detail"] == {
                "code": "rate_limited",
                "message": "Too many requests. Please pause briefly.",
            }
            and int(r3.headers.get("Retry-After", "0")) >= 1
        )

        t1 = client.post("/api/tts", json={"text": "नमस्ते", "language_code": "hi-IN"})
        t2 = client.post("/api/tts", json={"text": "नमस्ते", "language_code": "hi-IN"})
        t3 = client.post("/api/tts", json={"text": "नमस्ते", "language_code": "hi-IN"})
        tts_429_ok = (
            t1.status_code == 503
            and t2.status_code == 503
            and t3.status_code == 429
            and t3.json()["detail"]["code"] == "rate_limited"
            and int(t3.headers.get("Retry-After", "0")) >= 1
        )

        p1 = client.post("/api/story/paragraph", json={"session_id": rl_sid, "text": "One."})
        p2 = client.post("/api/story/paragraph", json={"session_id": rl_sid, "text": "Two."})
        p3 = client.post("/api/story/paragraph", json={"session_id": rl_sid, "text": "Three."})
        para_429_ok = (
            p1.status_code == 200
            and p2.status_code == 200
            and p3.status_code == 429
            and p3.json()["detail"]["code"] == "rate_limited"
            and int(p3.headers.get("Retry-After", "0")) >= 1
        )

    # 4. Verify limiter bounds memory under IP flood and enforces global limit.
    tiny = backend_main._SlidingWindowLimiter(window_seconds=60.0, max_buckets=10)
    for i in range(40):
        tiny.check_and_record("llm", f"10.0.0.{i}", per_ip_limit=5, global_limit=500)
    bucket_bound_ok = len(tiny._buckets) <= 10

    g_lim = backend_main._SlidingWindowLimiter(window_seconds=60.0, max_buckets=20)
    g1, _ = g_lim.check_and_record("tts", "10.0.0.1", per_ip_limit=10, global_limit=2)
    g2, _ = g_lim.check_and_record("tts", "10.0.0.2", per_ip_limit=10, global_limit=2)
    g3, g_retry = g_lim.check_and_record("tts", "10.0.0.3", per_ip_limit=10, global_limit=2)
    global_ok = g1 and g2 and (not g3) and g_retry >= 1

    backend_main.rate_limiter.reset()
    backend_main.story_engine._sessions.clear()

    ok = (
        docker_ok
        and render_ok
        and ip_ok
        and llm_429_ok
        and tts_429_ok
        and para_429_ok
        and bucket_bound_ok
        and global_ok
    )
    return CheckResult(
        "Proxy trust & HTTP 429 rate limits",
        "offline",
        "PASS" if ok else "FAIL",
        (
            f"docker={docker_ok}, render={render_ok}, ip={ip_ok}, llm429={llm_429_ok}, "
            f"tts429={tts_429_ok}, para429={para_429_ok}, bound={bucket_bound_ok}, global={global_ok}"
        ),
    )


def _check_ws_origin_caps_and_controls() -> CheckResult:
    fake_settings = sarvam_client.BackendSettings(
        sarvam_api_key="test-key",
        sarvam_stt_model="saaras:v4",
        sarvam_prism_model="sarvam-prism",
        sarvam_llm_model="sarvam-105b",
        intent_confidence_threshold=0.7,
        cors_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        sleep_timeout_seconds=120,
        env_file_exists=False,
    )

    class _FakeProxy:
        update_calls = 0

        def __init__(self, *, api_key, emit_event, model, keyterms=None, language_code=None, mode=None) -> None:
            self._emit_event = emit_event

        async def connect(self) -> bool:
            return True

        async def send_audio(self, pcm_bytes: bytes) -> None:
            return None

        async def update_keyterms(self, keyterms, *, language_code=None) -> bool:
            _FakeProxy.update_calls += 1
            return True

        async def close(self) -> None:
            return None

    client = TestClient(backend_main.app)
    backend_main._ws_connections_global = 0
    backend_main._ws_connections_by_ip.clear()

    with (
        patch.object(backend_main, "load_settings", return_value=fake_settings),
        patch.object(backend_main, "SaarasRealtimeProxy", _FakeProxy),
    ):
        # 1. Disallowed Origin, spoofed suffix, and null Origin are rejected pre-accept.
        bad_origins_rejected = True
        for bad_origin in (
            "https://evil.example",
            "http://127.0.0.1:8000.evil.example",
            "null",
        ):
            rejected = False
            try:
                with client.websocket_connect(
                    "/ws/stt",
                    headers={"origin": bad_origin, "host": "127.0.0.1:8000"},
                ):
                    pass
            except WebSocketDisconnect as exc:
                rejected = exc.code == 1008
            if not rejected:
                bad_origins_rejected = False

        # 2. Allowed Vite dev origin & same-origin production host pass Origin check (with init frame).
        with client.websocket_connect(
            "/ws/stt",
            headers={"origin": "http://127.0.0.1:5173", "host": "127.0.0.1:8000"},
        ) as ws:
            ws.send_json({"type": "init", "session_id": "ws-vite-session-0001"})
            ws.send_json({"type": "ping"})
            vite_ok = ws.receive_json().get("type") == "pong"

        with client.websocket_connect(
            "/ws/stt",
            headers={"origin": "https://panna.example.com", "host": "panna.example.com"},
        ) as ws:
            ws.send_json({"type": "init", "session_id": "ws-same-origin-00001"})
            ws.send_json({"type": "ping"})
            same_origin_ok = ws.receive_json().get("type") == "pong"

        # 3. Oversized text control frame (> 8 KB) rejected before json.loads; rapid update_keyterms limited.
        _FakeProxy.update_calls = 0
        with client.websocket_connect(
            "/ws/stt",
            headers={"origin": "http://127.0.0.1:5173", "host": "127.0.0.1:8000"},
        ) as ws:
            ws.send_json({"type": "init", "session_id": "ws-ctrl-session-0001", "keyterms": ["Ravi"]})
            ws.send_text("x" * (backend_main.MAX_WS_TEXT_FRAME_BYTES + 200))
            oversized_evt = ws.receive_json()
            oversized_ok = (
                oversized_evt.get("type") == "error"
                and oversized_evt.get("code") == "frame_too_large"
            )

            ws.send_json({"type": "update_keyterms", "keyterms": ["Ravi"]})
            ws.send_json({"type": "update_keyterms", "keyterms": ["Meera"]})
            rl_evt = ws.receive_json()
            keyterms_rl_ok = (
                _FakeProxy.update_calls == 1
                and rl_evt.get("type") == "error"
                and rl_evt.get("code") == "rate_limited"
            )

        # 4. Concurrent per-IP cap (MAX_WS_PER_IP = 3) rejects 4th socket and cleans up counters.
        with (
            client.websocket_connect("/ws/stt") as ws1,
            client.websocket_connect("/ws/stt") as ws2,
            client.websocket_connect("/ws/stt") as ws3,
        ):
            ws1.send_json({"type": "init", "session_id": "ws-cap-session-00001"})
            ws2.send_json({"type": "init", "session_id": "ws-cap-session-00002"})
            ws3.send_json({"type": "init", "session_id": "ws-cap-session-00003"})
            fourth_rejected = False
            try:
                with client.websocket_connect("/ws/stt"):
                    pass
            except WebSocketDisconnect as exc:
                fourth_rejected = exc.code == 1008
            ws1.send_json({"type": "ping"})
            ws2.send_json({"type": "ping"})
            ws3.send_json({"type": "ping"})
            all_alive = (
                ws1.receive_json().get("type") == "pong"
                and ws2.receive_json().get("type") == "pong"
                and ws3.receive_json().get("type") == "pong"
            )

        # 5. Global cap (MAX_WS_GLOBAL = 20) rejects new connections cleanly.
        backend_main._ws_connections_global = backend_main.MAX_WS_GLOBAL
        global_rejected = False
        try:
            with client.websocket_connect("/ws/stt"):
                pass
        except WebSocketDisconnect as exc:
            global_rejected = exc.code == 1008
        backend_main._ws_connections_global = 0

    cleanup_ok = (
        backend_main._ws_connections_global == 0
        and len(backend_main._ws_connections_by_ip) == 0
    )
    ok = (
        bad_origins_rejected
        and vite_ok
        and same_origin_ok
        and oversized_ok
        and keyterms_rl_ok
        and fourth_rejected
        and all_alive
        and global_rejected
        and cleanup_ok
    )
    return CheckResult(
        "WS Origin, caps, 8KB & keyterms RL",
        "offline",
        "PASS" if ok else "FAIL",
        (
            f"bad_orig={bad_origins_rejected}, vite={vite_ok}, same={same_origin_ok}, "
            f"8kb={oversized_ok}, kt_rl={keyterms_rl_ok}, ip_cap={fourth_rejected}, "
            f"glob_cap={global_rejected}, clean={cleanup_ok}"
        ),
    )


def _check_session_id_isolation() -> CheckResult:
    backend_main.rate_limiter.reset()
    client = TestClient(backend_main.app)

    # 1. HTTP routes reject omitted, short, "default", and invalid session_id with 422.
    bad_ids = (None, "", "abc", "default", "bad id!@#", "a" * 129)
    http_ok = True
    for bad in bad_ids:
        state_headers = {} if bad is None else {"X-Panna-Session-Id": bad}
        if client.get("/api/story/state", headers=state_headers).status_code != 422:
            http_ok = False
        body = {"text": "Line."} if bad is None else {"session_id": bad, "text": "Line."}
        if client.post("/api/story/paragraph", json=body).status_code != 422:
            http_ok = False
        intent_body = (
            {"current_sentence": "Hello."}
            if bad is None
            else {"session_id": bad, "current_sentence": "Hello."}
        )
        if client.post("/api/intent", json=intent_body).status_code != 422:
            http_ok = False
        reset_body = {} if bad is None else {"session_id": bad}
        if client.post("/api/story/reset", json=reset_body).status_code != 422:
            http_ok = False

    # 2. WS /ws/stt closes with 1008 when init frame is invalid, non-init, binary-first, or timed out.
    fake_settings = sarvam_client.BackendSettings(
        sarvam_api_key="test-key",
        sarvam_stt_model="saaras:v4",
        sarvam_prism_model="sarvam-prism",
        sarvam_llm_model="sarvam-105b",
        intent_confidence_threshold=0.7,
        cors_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        sleep_timeout_seconds=120,
        env_file_exists=False,
    )

    class _NoopProxy:
        def __init__(self, *, api_key, emit_event, model, keyterms=None, language_code=None, mode=None) -> None:
            pass

        async def connect(self) -> bool:
            return True

        async def close(self) -> None:
            return None

    ws_reject_ok = True
    with (
        patch.object(backend_main, "load_settings", return_value=fake_settings),
        patch.object(backend_main, "SaarasRealtimeProxy", _NoopProxy),
    ):
        for bad_frame in (
            {"type": "ping"},
            {"type": "init", "session_id": "short"},
            {"type": "init", "session_id": "default"},
            {"type": "init", "session_id": "invalid id!@#$%^&*"},
            {"type": "init"},
        ):
            with client.websocket_connect("/ws/stt") as ws:
                ws.send_json(bad_frame)
                evt = ws.receive_json()
                closed_1008 = False
                try:
                    ws.receive_json()
                except WebSocketDisconnect as exc:
                    closed_1008 = exc.code == 1008
                if evt.get("code") != "invalid_session_id" or not closed_1008:
                    ws_reject_ok = False

        # Binary frame sent before init must close with 1008.
        with client.websocket_connect("/ws/stt") as ws:
            ws.send_bytes(b"\x00\x00" * 16)
            evt = ws.receive_json()
            closed_1008 = False
            try:
                ws.receive_json()
            except WebSocketDisconnect as exc:
                closed_1008 = exc.code == 1008
            if evt.get("code") != "invalid_session_id" or not closed_1008:
                ws_reject_ok = False

        # Timeout waiting for init frame closes with 1008.
        with (
            patch.object(backend_main, "WS_INIT_TIMEOUT_SECONDS", 0.05),
            client.websocket_connect("/ws/stt") as ws,
        ):
            evt = ws.receive_json()
            closed_1008 = False
            try:
                ws.receive_json()
            except WebSocketDisconnect as exc:
                closed_1008 = exc.code == 1008
            if evt.get("code") != "invalid_session_id" or not closed_1008:
                ws_reject_ok = False

    # 3. Verify frontend removed session_id from WS URL, gates PCM on init, and drops Math.random().
    audio_src = (FRONTEND_DIR / "src" / "hooks" / "useAudioStream.ts").read_text(encoding="utf-8")
    machine_src = (FRONTEND_DIR / "src" / "hooks" / "usePannaMachine.ts").read_text(encoding="utf-8")
    fe_ok = (
        "params.set('session_id'" not in audio_src
        and "type: 'init'" in audio_src
        and "!wsInitSentRef.current" in audio_src
        and "crypto.getRandomValues" in machine_src
        and "Math.random" not in machine_src
    )

    backend_main.rate_limiter.reset()
    ok = http_ok and ws_reject_ok and fe_ok
    return CheckResult(
        "Session ID isolation (422/1008/init/CSPRNG)",
        "offline",
        "PASS" if ok else "FAIL",
        f"http422={http_ok}, ws1008={ws_reject_ok}, fe_init_csprng={fe_ok}",
    )


async def _check_cr02_session_dos_gaps() -> CheckResult:
    backend_main.rate_limiter.reset()
    backend_main.story_engine._sessions.clear()
    client = TestClient(backend_main.app)

    # 1. Unknown session_id + default "hi-IN" on /api/story/language must NOT allocate a session.
    r_hi = client.post(
        "/api/story/language",
        json={"session_id": "unknown-default-hi-01", "explanation_language": "hi-IN"},
    )
    hi_no_alloc_ok = (
        r_hi.status_code == 200
        and r_hi.json()["supported"] is True
        and r_hi.json()["changed"] is False
        and r_hi.json()["explanation_language"] == "hi-IN"
        and len(backend_main.story_engine._sessions) == 0
    )

    # 2. StoryEngine.fix_name & StoryEngine.who_is must NOT allocate for unknown session_id.
    eng = StoryEngine()

    async def fail_if_called(sys_p: str, usr: str, name: str, schema: dict, model: type, **kwargs):
        raise AssertionError("LLM must not be called on unknown empty session")

    r_who = await eng.who_is("unknown-whois-sess-01", fail_if_called, character_ref="Ravi")
    r_fix = await eng.fix_name("unknown-fixname-ss-01", fail_if_called, utterance="Raavi not Ravi")
    who_fix_no_alloc_ok = (
        not r_who.found
        and r_fix.old_name == ""
        and r_fix.corrected_name == ""
        and len(eng._sessions) == 0
    )

    # 3. GET /api/story/state & POST /api/story/reset enforce HTTP 429; paragraph enforces global limit.
    tight = sarvam_client.BackendSettings(
        sarvam_api_key=None,
        sarvam_stt_model="saaras:v4",
        sarvam_prism_model="sarvam-prism",
        sarvam_llm_model="sarvam-105b",
        intent_confidence_threshold=0.7,
        cors_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        sleep_timeout_seconds=120,
        env_file_exists=False,
        rate_limit_state_per_ip=2,
        rate_limit_state_global=10,
        rate_limit_reset_per_ip=2,
        rate_limit_reset_global=10,
        rate_limit_paragraph_per_ip=50,
        rate_limit_paragraph_global=3,
        rate_limit_new_session_per_ip=5,
    )
    with patch.object(backend_main, "load_settings", return_value=tight):
        hdr = {"X-Panna-Session-Id": "state-rl-session-0001"}
        s1 = client.get("/api/story/state", headers=hdr)
        s2 = client.get("/api/story/state", headers=hdr)
        s3 = client.get("/api/story/state", headers=hdr)
        state_429_ok = (
            s1.status_code == 200
            and s2.status_code == 200
            and s3.status_code == 429
            and int(s3.headers.get("Retry-After", "0")) >= 1
        )

        rs_body = {"session_id": "reset-rl-session-0001", "keep_language": False}
        rs1 = client.post("/api/story/reset", json=rs_body)
        rs2 = client.post("/api/story/reset", json=rs_body)
        rs3 = client.post("/api/story/reset", json=rs_body)
        reset_429_ok = (
            rs1.status_code == 200
            and rs2.status_code == 200
            and rs3.status_code == 429
            and int(rs3.headers.get("Retry-After", "0")) >= 1
        )

        # Global paragraph cap (3) stops the 4th write even on the same session.
        para_sid = "para-global-sess-0001"
        p1 = client.post("/api/story/paragraph", json={"session_id": para_sid, "text": "L1"})
        p2 = client.post("/api/story/paragraph", json={"session_id": para_sid, "text": "L2"})
        p3 = client.post("/api/story/paragraph", json={"session_id": para_sid, "text": "L3"})
        p4 = client.post("/api/story/paragraph", json={"session_id": para_sid, "text": "L4"})
        para_global_ok = (
            p1.status_code == 200
            and p2.status_code == 200
            and p3.status_code == 200
            and p4.status_code == 429
        )

    # 4. Rotating fresh session_ids from one IP hits new-session cap (5/min) without evicting existing session.
    backend_main.rate_limiter.reset()
    backend_main.story_engine._sessions.clear()
    victim_id = "existing-victim-sess1"
    await backend_main.story_engine.append_paragraph(victim_id, "Protected line.")

    new_sess_settings = sarvam_client.BackendSettings(
        sarvam_api_key=None,
        sarvam_stt_model="saaras:v4",
        sarvam_prism_model="sarvam-prism",
        sarvam_llm_model="sarvam-105b",
        intent_confidence_threshold=0.7,
        cors_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        sleep_timeout_seconds=120,
        env_file_exists=False,
        rate_limit_paragraph_per_ip=50,
        rate_limit_paragraph_global=100,
        rate_limit_new_session_per_ip=5,
    )
    with patch.object(backend_main, "load_settings", return_value=new_sess_settings):
        statuses = [
            client.post(
                "/api/story/paragraph",
                json={"session_id": f"rotating-sess-00000{i}", "text": "Spam."},
            ).status_code
            for i in range(6)
        ]
        # Existing victim session still accepts paragraphs without hitting new-session cap.
        existing_ok = (
            client.post(
                "/api/story/paragraph",
                json={"session_id": victim_id, "text": "Second line."},
            ).status_code
            == 200
        )
    new_session_cap_ok = (
        statuses == [200, 200, 200, 200, 200, 429]
        and victim_id in backend_main.story_engine._sessions
        and len(backend_main.story_engine._sessions) == 6
        and existing_ok
    )

    backend_main.rate_limiter.reset()
    backend_main.story_engine._sessions.clear()

    ok = (
        hi_no_alloc_ok
        and who_fix_no_alloc_ok
        and state_429_ok
        and reset_429_ok
        and para_global_ok
        and new_session_cap_ok
    )
    return CheckResult(
        "CR-02 session-alloc & rate-limit gaps",
        "offline",
        "PASS" if ok else "FAIL",
        (
            f"hi={hi_no_alloc_ok}, who_fix={who_fix_no_alloc_ok}, state429={state_429_ok}, "
            f"reset429={reset_429_ok}, para_glob={para_global_ok}, new_cap={new_session_cap_ok}"
        ),
    )


async def _check_cr05_cr06_concurrency() -> CheckResult:
    # 1. CR-05: Failed StoryEngine.explain must not mutate explanation_language or last_explained_index,
    #    even when a new paragraph is appended concurrently while the LLM call is in flight.
    eng = StoryEngine()
    sid = "concurrency-explain-01"
    await eng.append_paragraph(sid, "Ravi carried a lantern.")

    llm_started = asyncio.Event()
    release_llm = asyncio.Event()

    async def slow_failing_llm(sys_p: str, usr: str, name: str, schema: dict, model: type, **kwargs):
        llm_started.set()
        await release_llm.wait()
        raise RuntimeError("simulated upstream failure")

    explain_task = asyncio.create_task(
        eng.explain(sid, slow_failing_llm, explanation_language="ta-IN")
    )
    await asyncio.wait_for(llm_started.wait(), timeout=1.0)
    await asyncio.wait_for(
        eng.append_paragraph(sid, "Meera waited near the gate."),
        timeout=1.0,
    )
    release_llm.set()
    rec = await explain_task
    sess = eng.get_session(sid)
    cr05_explain_ok = (
        rec.recovered_from_error is True
        and rec.explanation_language == "hi-IN"
        and sess.explanation_language == "hi-IN"
        and sess.last_explained_index == 0
        and sess.read_paragraphs == ["Ravi carried a lantern.", "Meera waited near the gate."]
    )

    # Also verify explain(new_text=...) failure leaves state untouched.
    async def immediate_fail_llm(sys_p: str, usr: str, name: str, schema: dict, model: type, **kwargs):
        raise RuntimeError("simulated failure")

    rec_new = await eng.explain(
        sid,
        immediate_fail_llm,
        new_text="Unsaved line.",
        explanation_language="mr-IN",
    )
    cr05_new_text_ok = (
        rec_new.recovered_from_error is True
        and sess.explanation_language == "hi-IN"
        and sess.last_explained_index == 0
        and sess.read_paragraphs == ["Ravi carried a lantern.", "Meera waited near the gate."]
    )

    # 2. CR-06: Overlapping SaarasRealtimeProxy.update_keyterms calls with identical keyterms
    #    send a live `config.update` over the SAME upstream socket (no reconnect, no flicker).
    class _FakeWs:
        def __init__(self) -> None:
            self._closed = asyncio.Event()
            self.sent: list[str] = []

        async def send(self, payload: str) -> None:
            self.sent.append(payload)

        async def close(self) -> None:
            self._closed.set()

        def __aiter__(self):
            return self._iter_msgs()

        async def _iter_msgs(self):
            await self._closed.wait()
            if False:
                yield ""

    connect_calls = 0

    async def fake_ws_connect(url: str, **kwargs):
        nonlocal connect_calls
        connect_calls += 1
        await asyncio.sleep(0.05)
        return _FakeWs()

    async def noop_emit(event) -> None:
        return None

    with patch.object(sarvam_client, "ws_connect", fake_ws_connect):
        proxy = sarvam_client.SaarasRealtimeProxy(
            api_key="test-key",
            emit_event=noop_emit,
        )
        initial_ok = await proxy.connect()
        first_task = proxy._reader_task
        r1, r2 = await asyncio.gather(
            proxy.update_keyterms(["Raavi"]),
            proxy.update_keyterms(["Raavi"]),
        )
        second_task = proxy._reader_task
        sent_payloads = list(proxy._ws.sent) if proxy._ws is not None else []
        config_updates = [
            json.loads(p) for p in sent_payloads if '"config.update"' in p
        ]
        reconnect_ok = (
            initial_ok
            and r1
            and r2
            and connect_calls == 1
            and len(config_updates) == 1
            and config_updates[0].get("event") == "config.update"
            and "Raavi" in config_updates[0].get("keyterms", "")
            and first_task is second_task
            and second_task is not None
            and not second_task.done()
        )
        await proxy.close()
        close_ok = proxy._reader_task is None and second_task is not None and second_task.done()

    # 3. Verify frontend single-authority keyterms sync & utterance serialization queue invariants.
    audio_src = (FRONTEND_DIR / "src" / "hooks" / "useAudioStream.ts").read_text(encoding="utf-8")
    machine_src = (FRONTEND_DIR / "src" / "hooks" / "usePannaMachine.ts").read_text(encoding="utf-8")
    sync_fn_match = re.search(
        r"const syncLocalKeyterms = useCallback\(\(terms: string\[\]\) => \{(.*?)\}, \[\]\);",
        audio_src,
        re.DOTALL,
    )
    fe_cr05_cr06_ok = (
        sync_fn_match is not None
        and "sanitizeKeyterms" in sync_fn_match.group(1)
        and "sendControlMessage" not in sync_fn_match.group(1)
        and "routeQueueRef" in machine_src
        and "sessionGenRef" in machine_src
        and "turnInFlightRef" in machine_src
        and "audioRef.current?.syncLocalKeyterms(" in machine_src
        and "audioRef.current?.updateKeyterms(" not in machine_src
    )

    ok = cr05_explain_ok and cr05_new_text_ok and reconnect_ok and close_ok and fe_cr05_cr06_ok
    return CheckResult(
        "CR-05/06 locking, rollback & keyterms",
        "offline",
        "PASS" if ok else "FAIL",
        (
            f"explain={cr05_explain_ok}, new_text={cr05_new_text_ok}, "
            f"reconnects={connect_calls - 1 if connect_calls else 0} ({reconnect_ok}), "
            f"closed_clean={close_ok}, fe={fe_cr05_cr06_ok}"
        ),
    )


def _check_cr07_cr08_cr09_invariants() -> CheckResult:
    audio_src = (FRONTEND_DIR / "src" / "hooks" / "useAudioStream.ts").read_text(encoding="utf-8")
    machine_src = (FRONTEND_DIR / "src" / "hooks" / "usePannaMachine.ts").read_text(encoding="utf-8")

    # CR-08: module-scoped WeakSet guards duplicate AudioWorklet.addModule on wake.
    cr08_ok = (
        "const loadedWorkletContexts = new WeakSet<AudioContext>();" in audio_src
        and "!loadedWorkletContexts.has(audioCtx)" in audio_src
        and "loadedWorkletContexts.add(audioCtx);" in audio_src
    )

    # CR-09: playbackTokenRef ghost-audio guard, terminal close codes, backpressure, mic error dot state.
    cr09_ok = (
        "const playbackTokenRef = useRef(0);" in audio_src
        and "playbackTokenRef.current += 1;" in audio_src
        and "const token = ++playbackTokenRef.current;" in audio_src
        and "playbackTokenRef.current !== token" in audio_src
        and "closeEvent.code === 1008" in audio_src
        and "reason === 'session_timeout'" in audio_src
        and "reason === 'client_closed'" in audio_src
        and "socket.bufferedAmount > MAX_WS_BUFFERED_BYTES" in audio_src
        and "onSocketTerminalClose" in audio_src
        and "onSocketTerminalClose: handleSocketTerminalClose" in machine_src
    )

    # CR-07: startRecallFlow never speaks CLOSE_CONFIRM_PROMPTS; 11-lang recall fallback matches backend;
    #        typed ApiError surfaces 413/429 whispers on paragraph, who_is, fix_name.
    recall_block = re.search(
        r"const RECALL_FALLBACK_FEEDBACK: Record<ExplanationLanguage, string> = \{(.*?)\};",
        machine_src,
        re.DOTALL,
    )
    recall_table_ok = recall_block is not None
    if recall_block is not None:
        block_text = recall_block.group(1)
        for lang, msg in RECALL_FALLBACK_FEEDBACK.items():
            if f"'{lang}': '{msg}'" not in block_text:
                recall_table_ok = False
                break

    start_recall_match = re.search(
        r"const startRecallFlow = useCallback\(async \(gen: number\) => \{(.*?)\n  \}, \[",
        machine_src,
        re.DOTALL,
    )
    no_close_prompt_in_recall = (
        start_recall_match is not None
        and "CLOSE_CONFIRM_PROMPTS" not in start_recall_match.group(1)
        and "RECALL_START_FALLBACK_MESSAGES[lang]" in start_recall_match.group(1)
    )
    api_err_ok = (
        "class ApiError extends Error" in machine_src
        and "retryAfter" in machine_src
        and "formatWhisperError" in machine_src
        and "[panna:paragraph:error]" in machine_src
        and "session_limit_exceeded" in machine_src
        and "Could not look up that character just now." in machine_src
        and "Could not update that name just now." in machine_src
    )
    cr07_ok = recall_table_ok and no_close_prompt_in_recall and api_err_ok

    ok = cr08_ok and cr09_ok and cr07_ok
    return CheckResult(
        "CR-07/08/09 worklet, WS & fallbacks",
        "offline",
        "PASS" if ok else "FAIL",
        f"cr08={cr08_ok}, cr09={cr09_ok}, cr07_table={recall_table_ok}, cr07_recall={no_close_prompt_in_recall}, cr07_err={api_err_ok}",
    )


def _check_phase4_perimeter_and_pooling() -> CheckResult:
    """CR-03/CR-12: WS Origin/rate-limit, CSP, TTS chunk cost, ASGI headers, settings cache."""
    backend_main.rate_limiter.reset()
    backend_main._ws_connections_global = 0
    backend_main._ws_connections_by_ip.clear()
    client = TestClient(backend_main.app)

    # 1. Pure ASGI SecurityHeadersMiddleware emits all headers on HTTP responses.
    health = client.get("/api/health")
    csp = health.headers.get("Content-Security-Policy", "")
    headers_ok = (
        health.status_code == 200
        and "X-Frame-Options" in health.headers
        and health.headers.get("X-Frame-Options") == "DENY"
        and health.headers.get("X-Content-Type-Options") == "nosniff"
        and "microphone=(self)" in health.headers.get("Permissions-Policy", "")
        and health.headers.get("Referrer-Policy") == "no-referrer"
        and "connect-src 'self'" in csp
        and "ws:" not in csp.split("connect-src", 1)[1].split(";", 1)[0].split()
        and "wss:" not in csp.split("connect-src", 1)[1].split(";", 1)[0].split()
    )

    # 2. CSP builder: production has no bare ws:/wss: wildcards; dev appends configured WS origins.
    prod_settings = sarvam_client.BackendSettings(
        sarvam_api_key="test-key",
        sarvam_stt_model="saaras:v4",
        sarvam_prism_model="sarvam-prism",
        sarvam_llm_model="sarvam-105b",
        intent_confidence_threshold=0.7,
        cors_origins=["https://panna.example.com"],
        sleep_timeout_seconds=120,
        env_file_exists=False,
        env="production",
    )
    dev_settings = sarvam_client.BackendSettings(
        sarvam_api_key="test-key",
        sarvam_stt_model="saaras:v4",
        sarvam_prism_model="sarvam-prism",
        sarvam_llm_model="sarvam-105b",
        intent_confidence_threshold=0.7,
        cors_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        sleep_timeout_seconds=120,
        env_file_exists=False,
        env="development",
    )
    prod_csp = backend_main.build_content_security_policy(prod_settings)
    dev_csp = backend_main.build_content_security_policy(dev_settings)
    prod_connect = prod_csp.split("connect-src", 1)[1].split(";", 1)[0].strip()
    dev_connect = dev_csp.split("connect-src", 1)[1].split(";", 1)[0].strip()
    csp_ok = (
        prod_connect == "'self'"
        and "ws:" not in prod_connect.split()
        and "wss:" not in prod_connect.split()
        and "ws://localhost:5173" in dev_connect
        and "ws://127.0.0.1:5173" in dev_connect
        and "ws:" not in dev_connect.split()
    )

    # 3. Missing Origin rejected with 1008 in production, allowed in dev.
    class _NoopProxy:
        def __init__(self, *, api_key, emit_event, model, keyterms=None, language_code=None, mode=None) -> None:
            pass

        async def connect(self) -> bool:
            return True

        async def close(self) -> None:
            return None

    prod_missing_rejected = False
    with (
        patch.object(backend_main, "load_settings", return_value=prod_settings),
        patch.object(backend_main, "SaarasRealtimeProxy", _NoopProxy),
    ):
        try:
            with client.websocket_connect("/ws/stt"):
                pass
        except WebSocketDisconnect as exc:
            prod_missing_rejected = exc.code == 1008

    dev_missing_allowed = False
    with (
        patch.object(backend_main, "load_settings", return_value=dev_settings),
        patch.object(backend_main, "SaarasRealtimeProxy", _NoopProxy),
        client.websocket_connect("/ws/stt") as ws,
    ):
        ws.send_json({"type": "init", "session_id": "ws-dev-no-origin-01"})
        ws.send_json({"type": "ping"})
        dev_missing_allowed = ws.receive_json().get("type") == "pong"

    # 4. WS handshake rate limit triggers cleanly under rapid connect/disconnect loops.
    backend_main.rate_limiter.reset()
    backend_main._ws_connections_global = 0
    backend_main._ws_connections_by_ip.clear()
    ws_handshake_limited = False
    with (
        patch.object(backend_main, "load_settings", return_value=dev_settings),
        patch.object(backend_main, "SaarasRealtimeProxy", _NoopProxy),
    ):
        for _ in range(backend_main.RATE_LIMIT_WS_HANDSHAKE_PER_IP):
            with client.websocket_connect("/ws/stt") as ws:
                ws.send_json({"type": "init", "session_id": "ws-handshake-loop-01"})
                ws.send_json({"type": "ping"})
                ws.receive_json()
        try:
            with client.websocket_connect("/ws/stt"):
                pass
        except WebSocketDisconnect as exc:
            ws_handshake_limited = exc.code == 1008 and exc.reason == "rate_limited"

    # 5. TTS chunk-weighted rate limiting: one 5000-char request costs 3 tokens.
    backend_main.rate_limiter.reset()
    tts_settings = sarvam_client.BackendSettings(
        sarvam_api_key=None,
        sarvam_stt_model="saaras:v4",
        sarvam_prism_model="sarvam-prism",
        sarvam_llm_model="sarvam-105b",
        intent_confidence_threshold=0.7,
        cors_origins=["http://localhost:5173"],
        sleep_timeout_seconds=120,
        env_file_exists=False,
        rate_limit_tts_per_ip=2,
        rate_limit_tts_global=10,
    )
    long_text = ("Sentence one. " * 400)[:5000]
    assert len(sarvam_client._split_tts_chunks(long_text)) == 3
    with patch.object(backend_main, "load_settings", return_value=tts_settings):
        r_tts = client.post("/api/tts", json={"text": long_text, "language_code": "hi-IN"})
    tts_cost_ok = r_tts.status_code == 429 and r_tts.json()["detail"]["code"] == "rate_limited"

    # 6. Settings cache returns same object until cleared.
    sarvam_client.clear_settings_cache()
    first = sarvam_client.load_settings()
    second = sarvam_client.load_settings()
    cache_ok = first is second
    sarvam_client.clear_settings_cache()
    third = sarvam_client.load_settings()
    cache_clear_ok = third is not first

    backend_main.rate_limiter.reset()
    backend_main._ws_connections_global = 0
    backend_main._ws_connections_by_ip.clear()
    backend_main.story_engine._sessions.clear()

    ok = (
        headers_ok
        and csp_ok
        and prod_missing_rejected
        and dev_missing_allowed
        and ws_handshake_limited
        and tts_cost_ok
        and cache_ok
        and cache_clear_ok
    )
    return CheckResult(
        "CR-03/12 WS/CSP/TTS/ASGI/cache",
        "offline",
        "PASS" if ok else "FAIL",
        (
            f"headers={headers_ok}, csp={csp_ok}, prod_no_origin={prod_missing_rejected}, "
            f"dev_no_origin={dev_missing_allowed}, ws_rl={ws_handshake_limited}, "
            f"tts_cost={tts_cost_ok}, cache={cache_ok}, cache_clear={cache_clear_ok}"
        ),
    )


async def _check_live_prism_eval(api_key: str, model: str, threshold: float) -> list[CheckResult]:
    results: list[CheckResult] = []
    correct = 0
    false_closes = 0
    dialogue_ok = True
    wait_explain_ok = False
    tamil_intent_ok = False

    for case in eval_prism.ALL_EVAL_CASES:
        res = await sarvam_client.classify_intent(
            api_key=api_key,
            current_sentence=case.current_sentence,
            previous_two_sentences=list(case.previous_two),
            pause_ms=case.pause_ms,
            app_state=case.app_state,
            character_options=eval_prism.DEFAULT_CHARACTERS,
            threshold=threshold,
            model=model,
        )
        intent_ok = res.intent == case.expected_intent
        lang_ok = case.expected_language is None or res.target_language == case.expected_language
        if intent_ok and lang_ok:
            correct += 1
        if case.expected_intent != "close" and res.intent == "close":
            false_closes += 1
        if case.case_id == 2 and res.intent != "story":
            dialogue_ok = False
        if case.case_id == 14 and res.intent == "explain":
            wait_explain_ok = True
        if case.case_id == 19 and res.intent == "change_language" and res.target_language == "ta-IN":
            tamil_intent_ok = True

    results.append(
        CheckResult(
            "Dialogue 'explain in English' -> story",
            "live",
            "PASS" if dialogue_ok else "FAIL",
            "kept as story" if dialogue_ok else "misclassified as non-story",
        )
    )
    results.append(
        CheckResult(
            "'Wait, what just happened?' -> explain",
            "live",
            "PASS" if wait_explain_ok else "FAIL",
            "routed to explain" if wait_explain_ok else "did not route to explain",
        )
    )
    results.append(
        CheckResult(
            "'Tamil mein batao' -> change_language(ta-IN)",
            "live",
            "PASS" if tamil_intent_ok else "FAIL",
            "routed to ta-IN" if tamil_intent_ok else "wrong intent or language",
        )
    )
    results.append(
        CheckResult(
            f"eval_prism >= 65/{len(eval_prism.ALL_EVAL_CASES)} & 0 false closes",
            "live",
            "PASS" if (correct >= 65 and false_closes == 0) else "FAIL",
            f"score={correct}/{len(eval_prism.ALL_EVAL_CASES)}, false_closes={false_closes}",
        )
    )
    return results


async def _check_live_11_languages(api_key: str, llm_model: str) -> CheckResult:
    engine = StoryEngine()
    sid = "live-11-lang"
    passed_langs: list[str] = []
    failed_langs: list[str] = []

    async def real_llm(sys_p: str, usr: str, name: str, schema: dict, model: type, **kwargs):
        return await sarvam_client.call_sarvam_105b_json(
            api_key=api_key,
            system_prompt=sys_p,
            user_prompt=usr,
            schema_name=name,
            json_schema=schema,
            response_model=model,
            model=llm_model,
        )

    await engine.explain(
        sid,
        real_llm,
        new_text="Ravi walked to the river with a brass lantern. Meera waited near the old bridge.",
    )

    for lang in ALL_11_LANGUAGES:
        try:
            lang_res = await engine.change_language(sid, lang, real_llm)
            summary = " ".join(lang_res.story_graph.summary_lines).strip()
            if not summary:
                raise ValueError("empty summary_lines")
            wav = await sarvam_client.synthesize_speech(
                api_key=api_key,
                text=summary,
                language_code=lang,
            )
            if len(wav) <= 44:
                raise ValueError("empty wav output")
            passed_langs.append(lang)
        except Exception as exc:  # noqa: BLE001 - live check records per-language failures
            failed_langs.append(f"{lang}:{type(exc).__name__}")

    if failed_langs:
        return CheckResult(
            "Live 11 languages (story JSON + Bulbul TTS)",
            "live",
            "FAIL",
            f"passed={len(passed_langs)}/11, failed={failed_langs[:4]}",
        )
    return CheckResult(
        "Live 11 languages (story JSON + Bulbul TTS)",
        "live",
        "PASS",
        "11/11 returned valid JSON summary + WAV audio",
    )


def _print_table(results: list[CheckResult]) -> None:
    print()
    print(f"{'STATUS':<8} {'MODE':<8} {'CRITERION':<46} DETAIL")
    print("-" * 112)
    for row in results:
        print(f"{row.status:<8} {row.mode:<8} {row.criterion:<46} {row.detail}")
    print("-" * 112)
    passed = sum(1 for r in results if r.status == "PASS")
    failed = sum(1 for r in results if r.status == "FAIL")
    pending = sum(1 for r in results if r.status == "PENDING")
    print(f"Summary: {passed} PASS | {failed} FAIL | {pending} PENDING")


async def _run_all() -> int:
    settings = sarvam_client.load_settings()
    results: list[CheckResult] = [
        _check_security_and_no_audio(settings.sarvam_api_key),
        await _check_3_paragraphs_offline(),
        await _check_dialogue_and_language_offline(),
        await _check_11_langs_contract_offline(),
        await _check_resilience_offline(),
        await _check_unknown_session_no_alloc(),
        _check_session_lru_and_ttl_eviction(),
        await _check_per_session_caps_and_http_413(),
        _check_regex_override_backslash_safety(),
        _check_http_rate_limit_and_proxy_trust(),
        _check_ws_origin_caps_and_controls(),
        _check_session_id_isolation(),
        await _check_cr02_session_dos_gaps(),
        await _check_cr05_cr06_concurrency(),
        _check_cr07_cr08_cr09_invariants(),
        _check_phase4_perimeter_and_pooling(),
    ]

    # Run offline eval_prism schema check as well.
    try:
        rc = eval_prism.run_dry_run_checks(settings.intent_confidence_threshold)
        results.append(
            CheckResult(
                "eval_prism 74-case dataset & schema",
                "offline",
                "PASS" if rc == 0 else "FAIL",
                "74 unique cases, 16 adversarial, od-IN verified",
            )
        )
    except Exception as exc:  # noqa: BLE001 - acceptance matrix records check failure
        results.append(CheckResult("eval_prism 74-case dataset & schema", "offline", "FAIL", str(exc)))

    if settings.has_api_key and settings.sarvam_api_key:
        results.extend(
            await _check_live_prism_eval(
                settings.sarvam_api_key,
                settings.sarvam_prism_model,
                settings.intent_confidence_threshold,
            )
        )
        results.append(
            await _check_live_11_languages(settings.sarvam_api_key, settings.sarvam_llm_model)
        )
    else:
        for name in (
            "Live: 'explain in English' dialogue -> story",
            "Live: 'Wait, what just happened?' -> explain",
            "Live: 'Tamil mein batao' -> ta-IN redraw",
            "Live: eval_prism >= 65/74 & 0 false closes",
            "Live: 11 languages (105B JSON + Bulbul WAV)",
        ):
            results.append(
                CheckResult(
                    name,
                    "live",
                    "PENDING",
                    "Set SARVAM_API_KEY in backend/.env to run",
                )
            )

    _print_table(results)
    if any(r.status == "FAIL" for r in results):
        return 1
    return 0


def main() -> int:
    return asyncio.run(_run_all())


if __name__ == "__main__":
    raise SystemExit(main())
