"""Schema validation and sanitizer tests."""

from __future__ import annotations

import pytest
from pydantic import ValidationError
from schemas import (
    InitControl,
    IntentRequest,
    KeytermsControl,
    StoryParagraphRequest,
    TtsRequest,
    sanitize_keyterms,
)


def test_sanitize_keyterms_dedupes_case_insensitively_and_caps() -> None:
    terms = ["Ravi", "ravi", "RAVI", " Meera ", "", "x" * 100]
    cleaned = sanitize_keyterms(terms)
    assert cleaned == ["Ravi", "Meera", "x" * 64]


def test_sanitize_keyterms_caps_at_50() -> None:
    cleaned = sanitize_keyterms([f"term{i}" for i in range(80)])
    assert len(cleaned) == 50


def test_init_control_requires_valid_session_id() -> None:
    ok = InitControl.model_validate({"type": "init", "session_id": "a" * 16})
    assert ok.session_id == "a" * 16
    with pytest.raises(ValidationError):
        InitControl.model_validate({"type": "init", "session_id": "short"})
    with pytest.raises(ValidationError):
        InitControl.model_validate({"type": "init", "session_id": "bad id!@#$%^&*()"})


def test_init_control_sanitizes_keyterms() -> None:
    control = InitControl.model_validate(
        {"type": "init", "session_id": "b" * 16, "keyterms": ["Ravi", "ravi", "Meera"]}
    )
    assert control.keyterms == ["Ravi", "Meera"]


def test_keyterms_control_rejects_non_string_entries() -> None:
    with pytest.raises(ValidationError):
        KeytermsControl.model_validate({"type": "update_keyterms", "keyterms": ["ok", 3]})


def test_intent_request_rejects_empty_sentence_and_bad_session() -> None:
    with pytest.raises(ValidationError):
        IntentRequest.model_validate({"session_id": "c" * 16, "current_sentence": "   "})
    with pytest.raises(ValidationError):
        IntentRequest.model_validate({"session_id": "bad", "current_sentence": "Hello."})


def test_story_paragraph_rejects_oversized_text() -> None:
    with pytest.raises(ValidationError):
        StoryParagraphRequest.model_validate({"session_id": "d" * 16, "text": "x" * 4001})


def test_tts_request_validates_length_and_pace() -> None:
    ok = TtsRequest.model_validate({"text": "नमस्ते", "language_code": "hi-IN", "pace": 1.0})
    assert ok.language_code == "hi-IN"
    with pytest.raises(ValidationError):
        TtsRequest.model_validate({"text": "x" * 5001})
    with pytest.raises(ValidationError):
        TtsRequest.model_validate({"text": "hi", "pace": 5.0})
    with pytest.raises(ValidationError):
        TtsRequest.model_validate({"text": "hi", "language_code": "fr-FR"})
