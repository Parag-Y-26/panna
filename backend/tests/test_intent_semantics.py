"""Semantic intent-layer invariants: no keyword triggers, expanded intents, context forwarding."""

from __future__ import annotations

import re
from pathlib import Path

import main as backend_main
import sarvam_client
from schemas import IntentRequest, IntentResponse

BACKEND_DIR = Path(__file__).resolve().parent.parent
FRONTEND_SRC = BACKEND_DIR.parent / "frontend" / "src"


def test_allowed_intents_include_new_navigation_intents() -> None:
    expected = {
        "story",
        "explain",
        "change_language",
        "who_is",
        "fix_name",
        "define_word",
        "create_page",
        "go_to_index",
        "pause",
        "resume",
        "close",
    }
    assert set(sarvam_client.ALLOWED_INTENTS) == expected
    assert set(sarvam_client.INTENT_CRITERIA) == expected
    assert set(sarvam_client.INTENT_THRESHOLDS) == expected
    assert set(backend_main.IntentResponse.model_fields["intent"].annotation.__args__) == expected


def test_intent_criteria_are_semantic_not_phrase_lists() -> None:
    for intent, criterion in sarvam_client.INTENT_CRITERIA.items():
        assert "e.g." not in criterion.lower(), f"{intent} criterion still lists fixed examples"
        assert "for example" not in criterion.lower(), f"{intent} criterion still lists fixed examples"
        assert "(" not in criterion, f"{intent} criterion contains parenthetical phrase lists"
        assert len(criterion) >= 80, f"{intent} criterion is too thin to be semantic"


def test_explain_criterion_covers_visualization_and_diagram_requests() -> None:
    explain = sarvam_client.INTENT_CRITERIA["explain"].lower()
    for term in ("visualize", "diagram", "map", "draw"):
        assert term in explain, f"explain criterion must cover {term!r} requests"
    create_page = sarvam_client.INTENT_CRITERIA["create_page"].lower()
    assert "diagram" in create_page and "visualize" in create_page
    instructions = sarvam_client.build_prism_intent_payload(
        current_sentence="Create diagram of this.",
        previous_two_sentences=[],
        pause_ms=0,
        app_state="READING",
    )["questions"]["intent"]["instructions"].lower()
    assert "story map" in instructions and "diagram" in instructions


def test_prism_instructions_cover_script_drift_and_addressee() -> None:
    payload = sarvam_client.build_prism_intent_payload(
        current_sentence="नया पेज खोलो",
        previous_two_sentences=[],
        pause_ms=0,
        app_state="READING",
    )
    instructions = payload["questions"]["intent"]["instructions"]
    assert "Devanagari" in instructions
    assert "Romanized" in instructions
    assert "addressee" in instructions
    assert "recent_context" in instructions
    assert "communicative goal" in instructions


def test_recent_context_is_forwarded_and_capped() -> None:
    payload = sarvam_client.build_prism_intent_payload(
        current_sentence="Show the index.",
        previous_two_sentences=["Ravi walked."],
        pause_ms=900,
        app_state="READING",
        recent_context=["One.", "Two.", "Three.", "Four."],
    )
    assert payload["state"]["recent_context"] == ["Two.", "Three.", "Four."]


def test_recent_context_omitted_when_empty() -> None:
    payload = sarvam_client.build_prism_intent_payload(
        current_sentence="Ravi walked.",
        previous_two_sentences=[],
        pause_ms=0,
        app_state="READING",
    )
    assert "recent_context" not in payload["state"]


def test_intent_request_accepts_recent_context() -> None:
    request = IntentRequest.model_validate(
        {
            "session_id": "a" * 16,
            "current_sentence": "Show the index.",
            "recent_context": ["A.", "B.", "C.", "D."],
        }
    )
    assert request.recent_context == ["B.", "C.", "D."]


def test_intent_response_exposes_detected_language_diagnostics() -> None:
    response = IntentResponse.model_validate(
        {
            "intent": "create_page",
            "raw_intent": "create_page",
            "confidence": 0.92,
            "threshold": 0.7,
            "used_fallback": False,
            "probabilities": {"create_page": 0.92, "story": 0.08},
            "detected_language": "mr-IN",
            "language_probability": 0.88,
        }
    )
    assert response.detected_language == "mr-IN"
    assert response.language_probability == 0.88


def test_parse_prism_intent_response_returns_detected_language() -> None:
    result = sarvam_client.parse_prism_intent_response(
        {
            "answers": {
                "intent": {
                    "type": "choice",
                    "choice": "go_to_index",
                    "confidence": 0.91,
                    "probabilities": {"go_to_index": 0.91, "story": 0.09},
                },
                "target_language": {
                    "type": "choice",
                    "choice": "unsupported",
                    "confidence": 0.9,
                    "probabilities": {"unsupported": 0.9},
                },
            }
        },
        current_sentence="Show the table of contents.",
        threshold=0.7,
        detected_language="or-IN",
        language_probability=0.77,
    )
    assert result.intent == "go_to_index"
    assert result.detected_language == "od-IN"
    assert result.language_probability == 0.77


def test_new_intents_use_baseline_threshold_not_stricter_close_guard() -> None:
    for intent in ("create_page", "go_to_index", "change_language"):
        assert sarvam_client.INTENT_THRESHOLDS[intent] == 0.70
        result = sarvam_client.parse_prism_intent_response(
            {
                "answers": {
                    "intent": {
                        "type": "choice",
                        "choice": intent,
                        "confidence": 0.74,
                        "probabilities": {intent: 0.74, "story": 0.26},
                    },
                    "target_language": {
                        "type": "choice",
                        "choice": "hi-IN",
                        "confidence": 0.8,
                        "probabilities": {"hi-IN": 0.8},
                    },
                }
            },
            current_sentence="Switch to Hindi.",
            threshold=0.70,
        )
        assert result.intent == intent
        assert result.used_fallback is False


def test_no_keyword_or_regex_intent_matching_in_production_code() -> None:
    forbidden_patterns = (
        re.compile(r"extractWordToDefine"),
        re.compile(r"PANNA_HINT_PATTERN"),
        re.compile(r"companion_hint_pattern"),
        re.compile(r"panna_mentioned"),
    )
    production_files = [
        BACKEND_DIR / "main.py",
        BACKEND_DIR / "sarvam_client.py",
        BACKEND_DIR / "schemas.py",
        BACKEND_DIR / "story_engine.py",
        FRONTEND_SRC / "hooks" / "usePannaMachine.ts",
        FRONTEND_SRC / "hooks" / "useAudioStream.ts",
    ]
    for path in production_files:
        text = path.read_text(encoding="utf-8")
        for pattern in forbidden_patterns:
            assert not pattern.search(text), f"{pattern.pattern} found in {path.name}"
