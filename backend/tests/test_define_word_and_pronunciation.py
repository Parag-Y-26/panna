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


def test_define_word_intent_is_registered() -> None:
    assert "define_word" in sarvam_client.ALLOWED_INTENTS
    assert "define_word" in sarvam_client.INTENT_CRITERIA
    assert "define_word" in sarvam_client.INTENT_THRESHOLDS


@pytest.mark.asyncio
async def test_define_word_returns_contextual_meaning() -> None:
    engine = StoryEngine()
    sid = "define-word-session-01"
    await engine.append_paragraph(sid, "Ravi held a small lantern in the fog.")

    async def llm(sys_p: str, usr: str, name: str, schema: dict, model: type):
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

    async def llm(sys_p: str, usr: str, name: str, schema: dict, model: type):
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
