"""Word-meaning lookup, pronunciation hints, and define_word intent tests."""

from __future__ import annotations

import main as backend_main
import pytest
import sarvam_client
from fastapi.testclient import TestClient
from schemas import LlmFixNameResult, LlmWordMeaning
from story_engine import StoryEngine


def test_apply_pronunciation_hints_replaces_display_name() -> None:
    out = sarvam_client.apply_pronunciation_hints(
        "Raavi walked to the river.", {"Raavi": "रावी"}
    )
    assert out == "रावी walked to the river."


def test_apply_pronunciation_hints_respects_word_boundaries() -> None:
    out = sarvam_client.apply_pronunciation_hints(
        "Raavindra walked.", {"Raavi": "रावी"}
    )
    assert out == "Raavindra walked."


def test_apply_pronunciation_hints_noop_without_hints() -> None:
    assert sarvam_client.apply_pronunciation_hints("Hello", {}) == "Hello"
    assert sarvam_client.apply_pronunciation_hints("Hello", None) == "Hello"


@pytest.mark.asyncio
async def test_synthesize_speech_stream_chunks_long_text_under_upstream_limit() -> None:
    """Long text (>3,500 chars) must be split into <=2,400-char upstream requests."""
    long_text = ("Sentence one. " * 400)[:5000]
    assert len(long_text) > 3500

    sent_payloads: list[dict] = []

    class _FakeResponse:
        status_code = 200

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def aiter_bytes(self):
            yield b"mp3-chunk"

    class _FakeClient:
        def stream(self, method, url, **kwargs):
            sent_payloads.append(kwargs["json"])
            return _FakeResponse()

    chunks = []
    async for chunk in sarvam_client.synthesize_speech_stream(
        api_key="test-key",
        text=long_text,
        language_code="hi-IN",
        client=_FakeClient(),  # type: ignore[arg-type]
    ):
        chunks.append(chunk)

    assert len(sent_payloads) >= 2
    assert all(len(payload["text"]) <= sarvam_client.SARVAM_TTS_MAX_CHARS for payload in sent_payloads)
    assert all(len(payload["text"]) <= 3500 for payload in sent_payloads)
    assert len(chunks) == len(sent_payloads)


def test_define_word_intent_is_registered() -> None:
    assert "define_word" in sarvam_client.ALLOWED_INTENTS
    assert "define_word" in sarvam_client.INTENT_CRITERIA
    assert "define_word" in sarvam_client.INTENT_THRESHOLDS


@pytest.mark.asyncio
async def test_define_word_falls_back_to_translate_when_llm_fails() -> None:
    engine = StoryEngine()
    sid = "define-word-fallback-01"
    await engine.append_paragraph(sid, "Ravi held a small lantern in the fog.")

    async def failing_llm(sys_p: str, usr: str, name: str, schema: dict, model: type, **kwargs):
        raise RuntimeError("llm down")

    async def fake_translate(word: str, target_language: str) -> str:
        assert word == "lantern"
        assert target_language == "hi-IN"
        return "लालटेन"

    result = await engine.define_word(
        sid,
        failing_llm,
        word="lantern",
        utterance="What does lantern mean?",
        translate_fn=fake_translate,
    )
    assert result.meaning == "लालटेन"
    assert result.recovered_from_error is True


@pytest.mark.asyncio
async def test_define_word_returns_contextual_meaning() -> None:
    engine = StoryEngine()
    sid = "define-word-session-01"
    await engine.append_paragraph(sid, "Ravi held a small lantern in the fog.")

    async def llm(sys_p: str, usr: str, name: str, schema: dict, model: type, **kwargs):
        assert "lantern" in usr
        return LlmWordMeaning(meaning="Lantern means a small lamp that gives light.")

    result = await engine.define_word(sid, llm, word="lantern", utterance="What does lantern mean?")
    assert result.word == "lantern"
    assert "lamp" in result.meaning
    assert result.recovered_from_error is False


@pytest.mark.asyncio
async def test_fix_name_returns_pronunciation_hint() -> None:
    engine = StoryEngine()
    sid = "fix-name-hint-0001"
    await engine.append_paragraph(sid, "Ravi walked.")

    async def llm(sys_p: str, usr: str, name: str, schema: dict, model: type, **kwargs):
        assert "pronunciation_hint" in sys_p
        return LlmFixNameResult(
            old_name="Ravi",
            corrected_name="Raavi",
            pronunciation_hint="रावी",
        )

    result = await engine.fix_name(sid, llm, utterance="Ravi nahi Raavi")
    assert result.corrected_name == "Raavi"
    assert result.pronunciation_hint == "रावी"


def test_define_word_endpoint_returns_meaning() -> None:
    from unittest.mock import patch

    settings = sarvam_client.BackendSettings(
        sarvam_api_key="test-key",
        sarvam_stt_model="saaras:v4",
        sarvam_prism_model="sarvam-prism",
        sarvam_llm_model="sarvam-105b",
        intent_confidence_threshold=0.7,
        cors_origins=["http://localhost:5173"],
        sleep_timeout_seconds=120,
        env_file_exists=False,
    )
    client = TestClient(backend_main.app)
    sid = "define-word-http-0001"
    with patch.object(backend_main, "load_settings", return_value=settings):
        client.post("/api/story/paragraph", json={"session_id": sid, "text": "Ravi held a lantern."})

        async def fake_llm(**kwargs):
            return LlmWordMeaning(meaning="A lantern is a small lamp.")

        with patch.object(backend_main, "call_sarvam_105b_json", fake_llm):
            response = client.post(
                "/api/story/define-word",
                json={"session_id": sid, "word": "lantern", "utterance": "What does lantern mean?"},
            )
    assert response.status_code == 200
    body = response.json()
    assert body["word"] == "lantern"
    assert "lamp" in body["meaning"]


@pytest.mark.asyncio
async def test_define_word_returns_exact_story_spelling_and_sentence_id() -> None:
    engine = StoryEngine()
    sid = "define-word-locate-01"
    await engine.append_paragraph(sid, "Ravi held a small Lantern in the fog.", sentence_id="s1")
    await engine.append_paragraph(sid, "The lantern flickered softly.", sentence_id="s2")

    async def llm(sys_p: str, usr: str, name: str, schema: dict, model: type, **kwargs):
        return LlmWordMeaning(word="lantern", meaning="A lantern is a small lamp.")

    result = await engine.define_word(sid, llm, utterance="What does lantern mean?")
    assert result.word == "lantern"
    assert result.sentence_id == "s2"


@pytest.mark.asyncio
async def test_define_word_honors_requested_target_language() -> None:
    engine = StoryEngine()
    sid = "define-word-lang-0001"
    await engine.append_paragraph(sid, "Ravi held a small lantern in the fog.")

    captured: dict[str, str] = {}

    async def llm(sys_p: str, usr: str, name: str, schema: dict, model: type, **kwargs):
        captured["sys"] = sys_p
        captured["usr"] = usr
        return LlmWordMeaning(word="lantern", meaning="लालटेन एक छोटा दीपक है।")

    result = await engine.define_word(
        sid,
        llm,
        utterance="Lantern ka matlab Hindi mein batao.",
        target_language="hi-IN",
    )
    assert result.explanation_language == "hi-IN"
    assert "Hindi" in captured["sys"]
    assert '"explanation_language":"hi-IN"' in captured["usr"]


def test_parse_prism_extracts_target_language_for_define_word() -> None:
    result = sarvam_client.parse_prism_intent_response(
        {
            "answers": {
                "intent": {
                    "type": "choice",
                    "choice": "define_word",
                    "confidence": 0.93,
                    "probabilities": {"define_word": 0.93, "story": 0.07},
                },
                "target_language": {
                    "type": "choice",
                    "choice": "mr-IN",
                    "confidence": 0.91,
                    "probabilities": {"mr-IN": 0.91, "unsupported": 0.09},
                },
            }
        },
        current_sentence="Lantern cha matlab Marathit sang.",
        threshold=0.7,
    )
    assert result.intent == "define_word"
    assert result.target_language == "mr-IN"


def test_parse_prism_define_word_without_language_leaves_target_none() -> None:
    result = sarvam_client.parse_prism_intent_response(
        {
            "answers": {
                "intent": {
                    "type": "choice",
                    "choice": "define_word",
                    "confidence": 0.9,
                    "probabilities": {"define_word": 0.9, "story": 0.1},
                },
                "target_language": {
                    "type": "choice",
                    "choice": "unsupported",
                    "confidence": 0.9,
                    "probabilities": {"unsupported": 0.9},
                },
            }
        },
        current_sentence="What does lantern mean?",
        threshold=0.7,
    )
    assert result.intent == "define_word"
    assert result.target_language is None
