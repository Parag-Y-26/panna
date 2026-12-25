"""StoryEngine session locking, caps, and recall tests."""

from __future__ import annotations

import pytest
from schemas import LlmStoryPatch, StoryCharacter, StoryRelationship
from story_engine import (
    MAX_ALL_CHARACTERS,
    MAX_READ_PARAGRAPHS,
    SessionLimitExceededError,
    StoryEngine,
)


async def _seed_llm(sys_p: str, usr: str, name: str, schema: dict, model: type, **kwargs):
    return LlmStoryPatch(
        upsert_characters=[
            StoryCharacter(id="c1", canonical_name="Ravi", aliases=[], uncertain=False, short_bio="Boy")
        ],
        add_relationships=[],
        add_events=["Ravi walked."],
        summary_lines=["रवि चला।"],
    )


@pytest.mark.asyncio
async def test_append_paragraph_and_state() -> None:
    engine = StoryEngine()
    state = await engine.append_paragraph("session-append-0001", "Ravi walked.")
    assert state.paragraph_count == 1
    assert state.explanation_language == "hi-IN"


@pytest.mark.asyncio
async def test_paragraph_cap_raises() -> None:
    engine = StoryEngine()
    sid = "session-cap-0001"
    for idx in range(MAX_READ_PARAGRAPHS):
        await engine.append_paragraph(sid, f"Line {idx}")
    with pytest.raises(SessionLimitExceededError):
        await engine.append_paragraph(sid, "One too many")


@pytest.mark.asyncio
async def test_explain_failure_rolls_back_state() -> None:
    engine = StoryEngine()
    sid = "session-rollback-0001"
    await engine.append_paragraph(sid, "Ravi carried a lantern.")

    async def failing_llm(sys_p: str, usr: str, name: str, schema: dict, model: type, **kwargs):
        raise RuntimeError("upstream down")

    result = await engine.explain(sid, failing_llm, explanation_language="ta-IN")
    session = engine.get_session(sid)
    assert result.recovered_from_error is True
    assert session.explanation_language == "hi-IN"
    assert session.last_explained_index == 0


@pytest.mark.asyncio
async def test_locked_name_override_wins_and_preserves_id() -> None:
    engine = StoryEngine()
    sid = "session-lock-0001"
    await engine.explain(sid, _seed_llm, new_text="Ravi walked.")
    session = engine.get_session(sid)
    graph = engine.apply_name_override(session, "Ravi", "Raavi")
    assert graph.characters[0].canonical_name == "Raavi"
    assert graph.characters[0].id == "c1"
    assert "c1" in session.locked_character_ids

    # A later patch using the old name must not overwrite the locked correction.
    engine.apply_patch(
        session,
        LlmStoryPatch(
            upsert_characters=[
                StoryCharacter(id="c1", canonical_name="Ravi", aliases=[], uncertain=False, short_bio="Boy")
            ],
            add_relationships=[],
            add_events=[],
            summary_lines=[],
        ),
    )
    assert session.all_characters["c1"].canonical_name == "Raavi"


@pytest.mark.asyncio
async def test_character_cap_keeps_locked_and_cleans_dangling_edges() -> None:
    engine = StoryEngine()
    session = engine.get_session("session-charcap-01")
    locked = StoryCharacter(id="c1", canonical_name="Raavi", aliases=[], uncertain=False, short_bio="Hero")
    session.all_characters["c1"] = locked
    session.locked_character_ids.add("c1")
    session.character_recency["c1"] = 0
    many = [
        StoryCharacter(id=f"c{i}", canonical_name=f"Villager{i}", aliases=[], uncertain=False, short_bio="Extra")
        for i in range(2, MAX_ALL_CHARACTERS + 15)
    ]
    engine.apply_patch(
        session,
        LlmStoryPatch(
            upsert_characters=many,
            add_relationships=[StoryRelationship(**{"from": "c2", "to": "c1", "label": "greeted"})],
            add_events=[],
            summary_lines=["ok"],
        ),
    )
    assert len(session.all_characters) == MAX_ALL_CHARACTERS
    assert "c1" in session.all_characters
    assert ("c2", "c1") not in session.all_relationships


@pytest.mark.asyncio
async def test_archived_character_count_reports_hidden_cast() -> None:
    engine = StoryEngine()
    session = engine.get_session("session-archived-01")
    many = [
        StoryCharacter(id=f"c{i}", canonical_name=f"Villager{i}", aliases=[], uncertain=False, short_bio="Extra")
        for i in range(1, 13)
    ]
    engine.apply_patch(
        session,
        LlmStoryPatch(
            upsert_characters=many,
            add_relationships=[],
            add_events=[],
            summary_lines=["ok"],
        ),
    )
    graph = session.story_graph
    assert len(graph.characters) == 8
    assert graph.archived_character_count == 4


@pytest.mark.asyncio
async def test_unknown_session_does_not_allocate() -> None:
    engine = StoryEngine()

    async def fail_if_called(sys_p: str, usr: str, name: str, schema: dict, model: type, **kwargs):
        raise AssertionError("LLM must not be called on unknown empty session")

    who = await engine.who_is("unknown-whois-sess-01", fail_if_called, character_ref="Ravi")
    fix = await engine.fix_name("unknown-fixname-ss-01", fail_if_called, utterance="Raavi not Ravi")
    assert who.found is False
    assert fix.old_name == ""
    assert len(engine._sessions) == 0


@pytest.mark.asyncio
async def test_recall_questions_and_feedback_use_read_text_only() -> None:
    engine = StoryEngine()
    sid = "session-recall-0001"
    await engine.append_paragraph(sid, "Ravi found a brass key near the gate.")

    async def recall_llm(sys_p: str, usr: str, name: str, schema: dict, model: type, **kwargs):
        from schemas import LlmRecallQuestions

        assert "NO-SPOILER" in sys_p
        return LlmRecallQuestions(questions=["Who found the key?", "Where was it?", "What colour?"])

    result = await engine.generate_recall_questions(sid, recall_llm)
    assert result.has_story is True
    assert len(result.questions) == 3
