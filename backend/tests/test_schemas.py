"""Schema validation and sanitizer tests."""

from __future__ import annotations

import pytest
from pydantic import ValidationError
from schemas import (
    InitControl,
    IntentRequest,
    KeytermsControl,
    LlmStoryPatch,
    RelationshipInvalidation,
    SceneContext,
    StoryCharacter,
    StoryGraph,
    StoryParagraphRequest,
    StoryRelationship,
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


def test_legacy_story_graph_payloads_default_new_fields() -> None:
    character = StoryCharacter.model_validate({"id": "c1", "canonical_name": "Ravi"})
    assert character.scene_location is None
    assert character.evidence_sentence_ids == []

    relationship = StoryRelationship.model_validate(
        {"from": "c1", "to": "c2", "label": "older brother"}
    )
    assert relationship.status == "explicit"
    assert relationship.confidence == 1.0
    assert relationship.basis == ""
    assert relationship.evidence_sentence_ids == []

    graph = StoryGraph.model_validate(
        {
            "characters": [{"id": "c1", "canonical_name": "Ravi"}],
            "relationships": [{"from": "c1", "to": "c2", "label": "friend"}],
        }
    )
    assert graph.scene_context is None
    assert graph.characters[0].scene_location is None
    assert graph.characters[0].evidence_sentence_ids == []
    assert graph.relationships[0].status == "explicit"
    assert graph.relationships[0].confidence == 1.0
    assert graph.relationships[0].basis == ""
    assert graph.relationships[0].evidence_sentence_ids == []


def test_scene_context_trims_drops_empties_and_enforces_limits() -> None:
    # Empties are dropped before max_length=5 runs.
    ctx = SceneContext.model_validate(
        {
            "location": "Old Courtyard",
            "mood_or_time": "Dusk",
            "key_objects": ["  lantern  ", "", "   ", "key", "letter", "tea", "  " + "x" * 40 + " "],
        }
    )
    assert ctx.key_objects == ["lantern", "key", "letter", "tea", "x" * 40]

    with pytest.raises(ValidationError):
        SceneContext.model_validate({"key_objects": ["a", "b", "c", "d", "e", "f"]})

    with pytest.raises(ValidationError):
        SceneContext.model_validate({"key_objects": ["x" * 41]})

    with pytest.raises(ValidationError):
        SceneContext.model_validate({"key_objects": ["lamp", 42]})

    with pytest.raises(ValidationError):
        SceneContext.model_validate({"key_objects": "lamp"})

    with pytest.raises(ValidationError):
        SceneContext.model_validate({"location": "L" * 81})

    with pytest.raises(ValidationError):
        SceneContext.model_validate({"mood_or_time": "M" * 81})

    with pytest.raises(ValidationError):
        SceneContext.model_validate({"unexpected": "nope"})


def test_story_relationship_status_and_confidence_bounds() -> None:
    for status in ("explicit", "inferred"):
        for confidence in (0.0, 1.0):
            rel = StoryRelationship.model_validate(
                {
                    "from": "c1",
                    "to": "c2",
                    "label": "knows",
                    "status": status,
                    "confidence": confidence,
                    "basis": "shared scene",
                    "evidence_sentence_ids": ["s1"],
                }
            )
            assert rel.status == status
            assert rel.confidence == confidence
            assert rel.basis == "shared scene"
            assert rel.evidence_sentence_ids == ["s1"]

    for bad_confidence in (-0.01, 1.01, float("nan")):
        with pytest.raises(ValidationError):
            StoryRelationship.model_validate(
                {"from": "c1", "to": "c2", "label": "knows", "confidence": bad_confidence}
            )

    with pytest.raises(ValidationError):
        StoryRelationship.model_validate(
            {"from": "c1", "to": "c2", "label": "knows", "status": "guessed"}
        )

    with pytest.raises(ValidationError):
        StoryRelationship.model_validate(
            {"from": "c1", "to": "c2", "label": "knows", "basis": "b" * 121}
        )


def test_story_character_scene_location_max_length_and_extra_forbid() -> None:
    char = StoryCharacter.model_validate(
        {
            "id": "c1",
            "canonical_name": "Meera",
            "scene_location": "Veranda",
            "evidence_sentence_ids": ["s2"],
        }
    )
    assert char.scene_location == "Veranda"
    assert char.evidence_sentence_ids == ["s2"]

    with pytest.raises(ValidationError):
        StoryCharacter.model_validate(
            {"id": "c1", "canonical_name": "Meera", "scene_location": "V" * 81}
        )

    with pytest.raises(ValidationError):
        StoryCharacter.model_validate({"id": "c1", "canonical_name": "Meera", "extra_field": True})


def test_relationship_invalidation_aliases_and_extra_forbid() -> None:
    by_alias = RelationshipInvalidation.model_validate({"from": "c1", "to": "c2"})
    assert by_alias.source == "c1"
    assert by_alias.target == "c2"

    by_name = RelationshipInvalidation.model_validate({"source": "c3", "target": "c4"})
    assert by_name.source == "c3"
    assert by_name.target == "c4"

    with pytest.raises(ValidationError):
        RelationshipInvalidation.model_validate({"from": "c1", "to": "c2", "extra": "bad"})

    with pytest.raises(ValidationError):
        RelationshipInvalidation.model_validate({"from": "", "to": "c2"})


def test_llm_story_patch_defaults_and_new_fields() -> None:
    empty = LlmStoryPatch.model_validate({})
    assert empty.scene_context is None
    assert empty.invalidate_relationships == []

    patch = LlmStoryPatch.model_validate(
        {
            "scene_context": {
                "location": "Tea Stall",
                "mood_or_time": "Morning",
                "key_objects": [" kettle ", ""],
            },
            "invalidate_relationships": [{"from": "c1", "to": "c2"}],
            "ignored_top_level_key": "allowed",
        }
    )
    assert patch.scene_context is not None
    assert patch.scene_context.location == "Tea Stall"
    assert patch.scene_context.key_objects == ["kettle"]
    assert len(patch.invalidate_relationships) == 1
    assert patch.invalidate_relationships[0].source == "c1"
    assert patch.invalidate_relationships[0].target == "c2"

    with pytest.raises(ValidationError):
        LlmStoryPatch.model_validate({"scene_context": {"location": "Room", "extra": 1}})
