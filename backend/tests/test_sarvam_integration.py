"""Sarvam integration invariants: v4 TTS personas, /v2 chat, per-intent thresholds."""

from __future__ import annotations

import re

from sarvam_client import (
    BULBUL_SPEAKERS_BY_LANGUAGE,
    INTENT_THRESHOLDS,
    SARVAM_CHAT_URL,
    parse_prism_intent_response,
)

# bulbul:v4-flash persona IDs follow `<name>_<language>_<style>` (e.g. roopa_hi_narration).
V4_PERSONA_PATTERN = re.compile(r"^[a-z]+_[a-z]{2}_[a-z_]+$")
# Bare bulbul:v3 short names that return HTTP 400 on v4-flash.
V3_SHORT_NAMES = {
    "shubh", "aditya", "ritu", "priya", "neha", "rahul", "pooja", "rohan", "simran",
    "kavya", "amit", "dev", "ishita", "shreya", "ratan", "varun", "manan", "sumit",
    "roopa", "kabir", "aayan", "ashutosh", "advait", "anand", "tanya", "tarun", "sunny",
    "mani", "gokul", "vijay", "shruti", "suhani", "mohit", "kavitha", "rehan", "soham",
    "rupali",
}


def test_all_tts_speakers_are_v4_personas_never_v3_short_names() -> None:
    for lang, speaker in BULBUL_SPEAKERS_BY_LANGUAGE.items():
        assert speaker not in V3_SHORT_NAMES, f"{lang} uses bare v3 short name {speaker!r}"
        assert V4_PERSONA_PATTERN.match(speaker), f"{lang} speaker {speaker!r} is not a v4 persona"


def test_ml_and_od_use_verified_v4_persona() -> None:
    assert BULBUL_SPEAKERS_BY_LANGUAGE["ml-IN"] == "roopa_hi_narration"
    assert BULBUL_SPEAKERS_BY_LANGUAGE["od-IN"] == "roopa_hi_narration"


def test_chat_endpoint_is_v2() -> None:
    assert SARVAM_CHAT_URL == "https://api.sarvam.ai/v2/chat/completions"


def test_per_intent_thresholds_close_is_strict() -> None:
    assert INTENT_THRESHOLDS["close"] == 0.85
    assert INTENT_THRESHOLDS["explain"] == 0.70
    assert INTENT_THRESHOLDS["who_is"] == 0.70
    assert INTENT_THRESHOLDS["change_language"] == 0.70
    assert INTENT_THRESHOLDS["fix_name"] == 0.70
    assert INTENT_THRESHOLDS["resume"] == 0.70


def _prism_payload(choice: str, confidence: float) -> dict:
    return {
        "answers": {
            "intent": {
                "type": "choice",
                "choice": choice,
                "confidence": confidence,
                "probabilities": {choice: confidence, "story": 1.0 - confidence},
            },
            "target_language": {
                "type": "choice",
                "choice": "unsupported",
                "confidence": 0.9,
                "probabilities": {"unsupported": 0.9},
            },
        }
    }


def test_close_between_070_and_085_falls_back_to_story() -> None:
    result = parse_prism_intent_response(
        _prism_payload("close", 0.80),
        current_sentence="Bas aaj ke liye itna, kaha dadaji ne.",
        threshold=0.70,
    )
    assert result.intent == "story"
    assert result.used_fallback is True
    assert result.threshold == 0.85


def test_close_at_or_above_085_is_accepted() -> None:
    result = parse_prism_intent_response(
        _prism_payload("close", 0.90),
        current_sentence="Close the book, I am done for today.",
        threshold=0.70,
    )
    assert result.intent == "close"
    assert result.used_fallback is False


def test_non_close_intent_uses_baseline_threshold() -> None:
    result = parse_prism_intent_response(
        _prism_payload("explain", 0.72),
        current_sentence="Wait, what just happened?",
        threshold=0.70,
    )
    assert result.intent == "explain"
    assert result.used_fallback is False
    assert result.threshold == 0.70
