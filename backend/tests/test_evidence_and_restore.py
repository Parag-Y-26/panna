"""Evidence-line highlighting and text-only restore tests."""

from __future__ import annotations

import main as backend_main
import pytest
from fastapi.testclient import TestClient
from schemas import (
    LlmRecallFeedback,
    LlmStoryPatch,
    SceneContext,
    StoryCharacter,
    StoryGraph,
    StoryRelationship,
)
from story_engine import SessionLimitExceededError, StoryEngine


async def _seed_llm(sys_p: str, usr: str, name: str, schema: dict, model: type, **kwargs):
    return LlmStoryPatch(
        upsert_characters=[
            StoryCharacter(id="c1", canonical_name="Ravi", aliases=[], uncertain=False, short_bio="Boy")
        ],
        add_relationships=[StoryRelationship(**{"from": "c1", "to": "c1", "label": "self"})],
        add_events=["Ravi walked."],
        summary_lines=["रवि चला।"],
    )


@pytest.mark.asyncio
async def test_recall_feedback_returns_correct_and_evidence_id() -> None:
    engine = StoryEngine()
    sid = "evidence-session-0001"
    await engine.append_paragraph(sid, "Ravi found a brass key near the gate.", sentence_id="s1")
    await engine.append_paragraph(sid, "Meera waited by the old bridge.", sentence_id="s2")

    async def feedback_llm(sys_p: str, usr: str, name: str, schema: dict, model: type, **kwargs):
        # Static prefix carries the numbered transcript; dynamic task carries the question.
        assert "[s1] Ravi found a brass key near the gate." in sys_p
        assert "evidence_sentence_id" in usr
        return LlmRecallFeedback(
            feedback="Actually, Ravi found the key near the gate.",
            correct=False,
            evidence_sentence_id="s1",
        )

    result = await engine.evaluate_recall_answer(
        sid,
        feedback_llm,
        question="Where did Meera find the key?",
        answer="At the bridge.",
        question_index=0,
    )
    assert result.correct is False
    assert result.evidence_sentence_id == "s1"


@pytest.mark.asyncio
async def test_recall_feedback_rejects_unknown_evidence_id() -> None:
    engine = StoryEngine()
    sid = "evidence-clamp-0001"
    await engine.append_paragraph(sid, "Ravi found a brass key near the gate.", sentence_id="s1")

    async def feedback_llm(sys_p: str, usr: str, name: str, schema: dict, model: type, **kwargs):
        return LlmRecallFeedback(
            feedback="Not quite.",
            correct=False,
            evidence_sentence_id="s99",
        )

    result = await engine.evaluate_recall_answer(
        sid,
        feedback_llm,
        question="Who found the key?",
        answer="Meera.",
        question_index=0,
    )
    assert result.evidence_sentence_id is None


@pytest.mark.asyncio
async def test_restore_session_rehydrates_graph_and_overrides() -> None:
    engine = StoryEngine()
    sid = "restore-session-0001"
    graph = StoryGraph(
        characters=[
            StoryCharacter(id="c1", canonical_name="Raavi", aliases=[], uncertain=False, short_bio="Hero")
        ],
        relationships=[],
        events=["Raavi walked."],
        summary_lines=["Raavi चला।"],
    )
    state = await engine.restore_session(
        sid,
        explanation_language="ta-IN",
        read_paragraphs=["Raavi walked.", "He found a key."],
        story_graph=graph,
        locked_name_overrides={"ravi": "Raavi"},
    )
    assert state.paragraph_count == 2
    assert state.explanation_language == "ta-IN"
    assert state.story_graph.characters[0].canonical_name == "Raavi"
    assert state.locked_name_overrides == {"ravi": "Raavi"}
    assert "Raavi" in state.keyterms


@pytest.mark.asyncio
async def test_restore_session_enforces_paragraph_cap() -> None:
    engine = StoryEngine()
    with pytest.raises(SessionLimitExceededError):
        await engine.restore_session(
            "restore-cap-0001",
            explanation_language="hi-IN",
            read_paragraphs=[f"Line {i}" for i in range(201)],
            story_graph=StoryGraph(),
            locked_name_overrides={},
        )


def test_recall_feedback_endpoint_returns_evidence_fields() -> None:
    from unittest.mock import patch

    import sarvam_client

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
    sid = "recall-http-session-01"
    with patch.object(backend_main, "load_settings", return_value=settings):
        client.post(
            "/api/story/paragraph",
            json={"session_id": sid, "text": "Ravi found a key.", "sentence_id": "s7"},
        )

        async def fake_feedback(**kwargs):
            return LlmRecallFeedback(
                feedback="Actually, Ravi found the key.",
                correct=False,
                evidence_sentence_id="s7",
            )

        with patch.object(backend_main, "call_sarvam_105b_json", fake_feedback):
            response = client.post(
                "/api/story/recall/feedback",
                json={
                    "session_id": sid,
                    "question": "Who found the key?",
                    "answer": "Meera.",
                    "question_index": 0,
                },
            )
    assert response.status_code == 200
    body = response.json()
    assert body["correct"] is False
    assert body["evidence_sentence_id"] == "s7"


def test_restore_endpoint_returns_state() -> None:
    client = TestClient(backend_main.app)
    response = client.post(
        "/api/story/restore",
        json={
            "session_id": "restore-http-0001",
            "explanation_language": "hi-IN",
            "read_paragraphs": ["Ravi walked."],
            "story_graph": {
                "characters": [
                    {
                        "id": "c1",
                        "canonical_name": "Ravi",
                        "aliases": [],
                        "uncertain": False,
                        "short_bio": "Boy",
                    }
                ],
                "relationships": [],
                "events": ["Ravi walked."],
                "summary_lines": ["रवि चला।"],
            },
            "locked_name_overrides": {},
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["paragraph_count"] == 1
    assert body["story_graph"]["characters"][0]["canonical_name"] == "Ravi"


@pytest.mark.asyncio
async def test_restore_session_preserves_phase3_provenance_and_scene_context() -> None:
    engine = StoryEngine()
    sid = "restore-provenance-0001"
    graph = StoryGraph(
        characters=[
            StoryCharacter(
                id="c1",
                canonical_name="Ravi",
                aliases=[],
                uncertain=False,
                short_bio="Guard",
                scene_location="Old Gate",
                evidence_sentence_ids=["s1"],
            ),
            StoryCharacter(
                id="c2",
                canonical_name="Meera",
                aliases=[],
                uncertain=False,
                short_bio="Traveler",
                scene_location="Well",
                evidence_sentence_ids=["s2"],
            ),
        ],
        relationships=[
            StoryRelationship(
                **{
                    "from": "c1",
                    "to": "c2",
                    "label": "trusts",
                    "status": "inferred",
                    "confidence": 0.65,
                    "basis": "shared secret note",
                    "evidence_sentence_ids": ["s1", "s2"],
                }
            )
        ],
        events=["Ravi met Meera."],
        summary_lines=["Ravi seems to trust Meera."],
        scene_context=SceneContext(
            location="Old Gate",
            mood_or_time="Dusk",
            key_objects=["brass key", "lantern"],
        ),
    )

    state = await engine.restore_session(
        sid,
        explanation_language="en-IN",
        read_paragraphs=["Ravi waited at the gate.", "Meera held a note."],
        story_graph=graph,
        locked_name_overrides={},
        sentence_ids=["s1", "s2"],
    )
    assert state.story_graph.scene_context == graph.scene_context
    chars = {c.id: c for c in state.story_graph.characters}
    assert chars["c1"].scene_location == "Old Gate"
    assert chars["c1"].evidence_sentence_ids == ["s1"]
    assert chars["c2"].evidence_sentence_ids == ["s2"]
    rel = state.story_graph.relationships[0]
    assert rel.status == "inferred"
    assert rel.confidence == 0.65
    assert rel.basis == "shared secret note"
    assert rel.evidence_sentence_ids == ["s1", "s2"]


def test_restore_endpoint_preserves_scene_context_and_relationship_provenance() -> None:
    client = TestClient(backend_main.app)
    response = client.post(
        "/api/story/restore",
        json={
            "session_id": "restore-http-p3-01",
            "explanation_language": "en-IN",
            "read_paragraphs": ["Ravi waited at the gate."],
            "story_graph": {
                "characters": [
                    {
                        "id": "c1",
                        "canonical_name": "Ravi",
                        "aliases": [],
                        "uncertain": False,
                        "short_bio": "Guard",
                        "scene_location": "Old Gate",
                        "evidence_sentence_ids": ["s1"],
                    },
                    {
                        "id": "c2",
                        "canonical_name": "Meera",
                        "aliases": [],
                        "uncertain": False,
                        "short_bio": "Traveler",
                        "scene_location": "Bridge",
                        "evidence_sentence_ids": ["s1"],
                    },
                ],
                "relationships": [
                    {
                        "from": "c1",
                        "to": "c2",
                        "label": "waits for",
                        "status": "inferred",
                        "confidence": 0.65,
                        "basis": "watching the bridge",
                        "evidence_sentence_ids": ["s1"],
                    }
                ],
                "events": ["Ravi waited."],
                "summary_lines": ["Ravi likely waits for Meera."],
                "scene_context": {
                    "location": "Old Gate",
                    "mood_or_time": "Evening",
                    "key_objects": ["lantern"],
                },
            },
            "locked_name_overrides": {},
            "sentence_ids": ["s1"],
        },
    )
    assert response.status_code == 200
    graph = response.json()["story_graph"]
    assert graph["scene_context"] == {
        "location": "Old Gate",
        "mood_or_time": "Evening",
        "key_objects": ["lantern"],
    }
    chars = {c["id"]: c for c in graph["characters"]}
    assert chars["c1"]["scene_location"] == "Old Gate"
    assert chars["c1"]["evidence_sentence_ids"] == ["s1"]
    assert chars["c2"]["scene_location"] == "Bridge"
    assert chars["c2"]["evidence_sentence_ids"] == ["s1"]
    assert graph["relationships"][0] == {
        "from": "c1",
        "to": "c2",
        "label": "waits for",
        "status": "inferred",
        "confidence": 0.65,
        "basis": "watching the bridge",
        "evidence_sentence_ids": ["s1"],
    }
