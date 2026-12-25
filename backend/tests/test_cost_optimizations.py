"""Cost/latency optimization tests: sliced context, delta patches, prefix cache, TTS cache."""

from __future__ import annotations

from unittest.mock import patch

import main as backend_main
import pytest
import sarvam_client
from fastapi.testclient import TestClient
from schemas import (
    LlmRecallFeedback,
    LlmRecallQuestions,
    LlmStoryPatch,
    LlmWordMeaning,
    StoryCharacter,
    StoryRelationship,
)
from story_engine import StoryEngine


@pytest.mark.asyncio
async def test_define_word_sends_sliced_context_not_full_transcript() -> None:
    engine = StoryEngine()
    sid = "slice-define-0001"
    for i in range(30):
        await engine.append_paragraph(sid, f"Filler sentence number {i} about the village.")
    await engine.append_paragraph(sid, "Ravi held a small lantern in the fog.", sentence_id="s31")
    await engine.append_paragraph(sid, "The lantern flickered.", sentence_id="s32")
    await engine.append_paragraph(sid, "Meera smiled.", sentence_id="s33")

    captured: dict[str, str] = {}

    async def llm(sys_p: str, usr: str, name: str, schema: dict, model: type, **kwargs):
        captured["usr"] = usr
        return LlmWordMeaning(meaning="A lantern is a small lamp.")

    await engine.define_word(sid, llm, word="lantern", utterance="What does lantern mean?")
    # Only the matching sentence + 1 before + 1 after are sent.
    assert "Ravi held a small lantern in the fog." in captured["usr"]
    assert "The lantern flickered." in captured["usr"]
    assert "Meera smiled." in captured["usr"]
    assert "Filler sentence number 0" not in captured["usr"]


@pytest.mark.asyncio
async def test_who_is_sends_only_character_mentions() -> None:
    engine = StoryEngine()
    sid = "slice-whois-0001"
    await engine.append_paragraph(sid, "Ravi walked to the river.", sentence_id="s1")
    for i in range(20):
        await engine.append_paragraph(sid, f"Unrelated filler line {i} about weather.", sentence_id=f"f{i}")
    await engine.append_paragraph(sid, "Meera waited by the bridge.", sentence_id="s2")

    async def seed_llm(sys_p: str, usr: str, name: str, schema: dict, model: type, **kwargs):
        return LlmStoryPatch(
            upsert_characters=[
                StoryCharacter(id="c1", canonical_name="Ravi", aliases=[], uncertain=False, short_bio="Boy")
            ],
            add_relationships=[],
            add_events=["Ravi walked."],
            summary_lines=["Ravi walked."],
        )

    await engine.explain(sid, seed_llm, new_text="Ravi walked to the river.")

    captured: dict[str, str] = {}

    async def who_llm(sys_p: str, usr: str, name: str, schema: dict, model: type, **kwargs):
        captured["usr"] = usr
        from schemas import LlmWhoIsResult

        return LlmWhoIsResult(character_id="c1", canonical_name="Ravi", found=True, uncertain=False, explanation="Ravi is the boy.")

    await engine.who_is(sid, who_llm, character_ref="Ravi")
    assert "Ravi walked to the river." in captured["usr"]
    assert "Unrelated filler line 0" not in captured["usr"]
    assert "Meera waited by the bridge." not in captured["usr"]


@pytest.mark.asyncio
async def test_explain_delta_patch_merges_without_dropping_prior_state() -> None:
    engine = StoryEngine()
    sid = "delta-merge-0001"

    async def first_llm(sys_p: str, usr: str, name: str, schema: dict, model: type, **kwargs):
        return LlmStoryPatch(
            upsert_characters=[
                StoryCharacter(id="c1", canonical_name="Ravi", aliases=[], uncertain=False, short_bio="Boy")
            ],
            add_relationships=[],
            add_events=["Ravi walked."],
            summary_lines=["Ravi walked."],
        )

    await engine.explain(sid, first_llm, new_text="Ravi walked.")

    async def second_llm(sys_p: str, usr: str, name: str, schema: dict, model: type, **kwargs):
        # Delta only mentions the new character + new edge + new event.
        return LlmStoryPatch(
            upsert_characters=[
                StoryCharacter(id="c2", canonical_name="Meera", aliases=[], uncertain=False, short_bio="Girl")
            ],
            add_relationships=[StoryRelationship(**{"from": "c1", "to": "c2", "label": "met"})],
            add_events=["Ravi met Meera."],
            summary_lines=["Ravi met Meera."],
        )

    result = await engine.explain(sid, second_llm, new_text="Ravi met Meera.")
    graph = result.story_graph
    ids = {c.id for c in graph.characters}
    assert ids == {"c1", "c2"}
    assert ("c1", "c2") in {(r.source, r.target) for r in graph.relationships}
    assert "Ravi walked." in graph.events
    assert "Ravi met Meera." in graph.events


@pytest.mark.asyncio
async def test_recall_turns_share_byte_identical_static_prefix() -> None:
    engine = StoryEngine()
    sid = "prefix-cache-0001"
    await engine.append_paragraph(sid, "Ravi found a brass key.", sentence_id="s1")
    await engine.append_paragraph(sid, "Meera waited by the bridge.", sentence_id="s2")

    prefixes: list[str] = []

    async def questions_llm(sys_p: str, usr: str, name: str, schema: dict, model: type, **kwargs):
        prefixes.append(sys_p)
        return LlmRecallQuestions(questions=["Who found the key?", "Where?", "What colour?"])

    async def feedback_llm(sys_p: str, usr: str, name: str, schema: dict, model: type, **kwargs):
        prefixes.append(sys_p)
        return LlmRecallFeedback(feedback="Good.", correct=True, evidence_sentence_id="s1")

    await engine.generate_recall_questions(sid, questions_llm)
    for idx in range(3):
        await engine.evaluate_recall_answer(
            sid,
            feedback_llm,
            question=f"Question {idx}?",
            answer="Answer.",
            question_index=idx,
        )

    assert len(prefixes) == 4
    assert all(prefix == prefixes[0] for prefix in prefixes)


def test_static_tts_cache_hit_skips_upstream_call() -> None:
    sarvam_client.clear_static_tts_cache()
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
    phrase = backend_main.RECALL_COMPLETE_MESSAGES["en-IN"]
    upstream_calls = 0

    async def fake_stream(**kwargs):
        nonlocal upstream_calls
        upstream_calls += 1
        yield b"mp3-bytes"

    with (
        patch.object(backend_main, "load_settings", return_value=settings),
        patch.object(backend_main, "synthesize_speech_stream", fake_stream),
    ):
        first = client.post("/api/tts", json={"text": phrase, "language_code": "en-IN"})
        second = client.post("/api/tts", json={"text": phrase, "language_code": "en-IN"})

    assert first.status_code == 200
    assert second.status_code == 200
    assert upstream_calls == 1
    assert second.headers.get("X-Panna-TTS-Cache") == "hit"
    sarvam_client.clear_static_tts_cache()
