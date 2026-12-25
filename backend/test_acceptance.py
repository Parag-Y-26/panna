"""Automated acceptance & smoke suite for Panna (Phase 5).

Usage:
    cd backend
    .\\.venv\\Scripts\\python.exe test_acceptance.py

Honesty rule:
- Offline structural, invariant, resilience, and security checks run always.
- Live Sarvam API checks (eval_prism >= 36/40, 11-language story JSON & Bulbul TTS,
  3-paragraph live merge, Tamil redraw) run ONLY when SARVAM_API_KEY is set in backend/.env.
  When the key is missing, those rows print SKIP/PENDING — never a fabricated PASS.
"""

from __future__ import annotations

import asyncio
import base64
import io
import os
import re
import subprocess
import sys
import typing
import wave
from dataclasses import dataclass
from pathlib import Path
from unittest.mock import patch

import httpx
from sarvamai.text_to_speech.client import TextToSpeechClient

import eval_prism
import sarvam_client
from schemas import (
    ExplanationLanguage,
    LlmStoryPatch,
    LlmTranslatedCharacter,
    LlmTranslatedGraph,
    LlmTranslatedRelationship,
    StoryCharacter,
    StoryRelationship,
)
from story_engine import SUPPORTED_LANGUAGE_LABELS, StoryEngine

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
        if "<button" in text.lower():
            issues.append(f"<button> element found in {file_path.relative_to(REPO_ROOT)}")
        for storage_tok in ("localStorage", "sessionStorage", "indexedDB"):
            if storage_tok in text:
                issues.append(f"{storage_tok} found in {file_path.relative_to(REPO_ROOT)}")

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
                if rel.endswith(".env") or "/.env" in rel:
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

    async def p1(sys_p: str, usr: str, name: str, schema: dict, model: type):
        assert "NO-SPOILER" in sys_p
        return LlmStoryPatch(
            characters=[
                StoryCharacter(
                    id="c1",
                    canonical_name="Ravi",
                    aliases=["the boy"],
                    uncertain=False,
                    short_bio="Carries a lantern",
                )
            ],
            relationships=[],
            events=["Ravi entered the lane"],
            summary_lines=["रवि गली में गया।"],
        )

    async def p2(sys_p: str, usr: str, name: str, schema: dict, model: type):
        return LlmStoryPatch(
            characters=[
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
            relationships=[
                StoryRelationship(**{"from": "dup_ravi", "to": "c2", "label": "met at gate"})
            ],
            events=["Ravi met Meera"],
            summary_lines=["रवि मीरा से मिला।"],
        )

    async def p3(sys_p: str, usr: str, name: str, schema: dict, model: type):
        return LlmStoryPatch(
            characters=[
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
            relationships=[
                StoryRelationship(**{"from": "c1", "to": "c2", "label": "gave brass key"})
            ],
            events=["Ravi handed key"],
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

    async def llm_hi(sys_p: str, usr: str, name: str, schema: dict, model: type):
        return LlmStoryPatch(
            characters=[
                StoryCharacter(id="c1", canonical_name="Ravi", aliases=[], uncertain=False, short_bio="लड़का"),
                StoryCharacter(id="c2", canonical_name="Meera", aliases=[], uncertain=False, short_bio="दोस्त"),
            ],
            relationships=[StoryRelationship(**{"from": "c1", "to": "c2", "label": "मदद की"})],
            events=["रवि ने मदद की"],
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
    async def llm_ta(sys_p: str, usr: str, name: str, schema: dict, model: type):
        return LlmTranslatedGraph(
            characters=[
                LlmTranslatedCharacter(id="c1", short_bio="சிறுவன்"),
                LlmTranslatedCharacter(id="c2", short_bio="தோழி"),
            ],
            relationships=[
                LlmTranslatedRelationship(**{"from": "c1", "to": "c2", "label": "உதவி செய்தான்"})
            ],
            events=["ரவி உதவி செய்தான்"],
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
        f"11/11 languages & speakers verified (Odia=od-IN)",
    )


async def _check_resilience_offline() -> CheckResult:
    engine = StoryEngine()
    sid = "accept-resilience"

    async def seed(sys_p: str, usr: str, name: str, schema: dict, model: type):
        return LlmStoryPatch(
            characters=[StoryCharacter(id="c1", canonical_name="Ravi", aliases=[], uncertain=False, short_bio="Boy")],
            relationships=[],
            events=["Start"],
            summary_lines=["शुरुआत।"],
        )

    await engine.explain(sid, seed, new_text="Ravi began his walk.")
    attempts = {"n": 0}

    async def bad_json_post(self, url, headers=None, json=None):
        attempts["n"] += 1
        return httpx.Response(200, json={"choices": [{"message": {"content": "{broken"}}]})

    async def failing_llm(sys_p: str, usr: str, name: str, schema: dict, model: type):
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


async def _check_live_prism_eval(api_key: str, model: str, threshold: float) -> list[CheckResult]:
    results: list[CheckResult] = []
    correct = 0
    false_closes = 0
    dialogue_ok = True
    wait_explain_ok = False
    tamil_intent_ok = False

    for case in eval_prism.EVAL_CASES:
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
            "eval_prism >= 36/40 & 0 false closes",
            "live",
            "PASS" if (correct >= 36 and false_closes == 0) else "FAIL",
            f"score={correct}/40, false_closes={false_closes}",
        )
    )
    return results


async def _check_live_11_languages(api_key: str, llm_model: str) -> CheckResult:
    engine = StoryEngine()
    sid = "live-11-lang"
    passed_langs: list[str] = []
    failed_langs: list[str] = []

    async def real_llm(sys_p: str, usr: str, name: str, schema: dict, model: type):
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
        except Exception as exc:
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
    ]

    # Run offline eval_prism schema check as well.
    try:
        rc = eval_prism.run_dry_run_checks(settings.intent_confidence_threshold)
        results.append(
            CheckResult(
                "eval_prism 40-case dataset & schema",
                "offline",
                "PASS" if rc == 0 else "FAIL",
                "40 unique cases, 10 adversarial, od-IN verified",
            )
        )
    except Exception as exc:
        results.append(CheckResult("eval_prism 40-case dataset & schema", "offline", "FAIL", str(exc)))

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
            "Live: eval_prism >= 36/40 & 0 false closes",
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
