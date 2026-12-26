"""StoryEngine session locking, caps, and recall tests."""

from __future__ import annotations

import json

import pytest
from schemas import (
    LlmStoryPatch,
    LlmTranslatedCharacter,
    LlmTranslatedGraph,
    LlmTranslatedRelationship,
    LlmWhoIsResult,
    RelationshipInvalidation,
    SceneContext,
    StoryCharacter,
    StoryRelationship,
)
from story_engine import (
    MAX_ALL_CHARACTERS,
    MAX_READ_PARAGRAPHS,
    NO_SPOILER_RULES,
    STORY_EXPLAIN_JSON_SCHEMA,
    TRANSLATE_GRAPH_JSON_SCHEMA,
    ReadSentence,
    SessionLimitExceededError,
    StoryEngine,
    _find_unlinked_cooccurring_pairs,
    _get_trailing_context,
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


def test_get_trailing_context_window_and_bounds() -> None:
    sentences = [
        ReadSentence(id="s1", text="One."),
        ReadSentence(id="s2", text="Two."),
        ReadSentence(id="s3", text="Three."),
        ReadSentence(id="s4", text="Four."),
    ]
    assert _get_trailing_context([], start_index=2, window=2) == []
    assert _get_trailing_context(sentences, start_index=0, window=2) == []
    assert _get_trailing_context(sentences, start_index=-1, window=2) == []
    assert _get_trailing_context(sentences, start_index=2, window=0) == []
    assert _get_trailing_context(sentences, start_index=1, window=2) == [
        {"id": "s1", "text": "One."}
    ]
    assert _get_trailing_context(sentences, start_index=4, window=2) == [
        {"id": "s3", "text": "Three."},
        {"id": "s4", "text": "Four."},
    ]
    assert _get_trailing_context(sentences, start_index=99, window=2) == [
        {"id": "s3", "text": "Three."},
        {"id": "s4", "text": "Four."},
    ]


@pytest.mark.asyncio
async def test_explain_sliding_trailing_context_and_stable_ids() -> None:
    engine = StoryEngine()
    sid = "session-trailing-ctx-01"
    captured_payloads: list[dict] = []

    async def capture_llm(sys_p: str, usr: str, name: str, schema: dict, model: type, **kwargs):
        captured_payloads.append(json.loads(usr))
        return LlmStoryPatch(
            upsert_characters=[
                StoryCharacter(id="c1", canonical_name="Ravi", aliases=[], uncertain=False, short_bio="Boy")
            ],
            add_relationships=[],
            add_events=[],
            summary_lines=["Ravi walked."],
        )

    await engine.explain(sid, capture_llm, new_text="Ravi entered the gate.")
    await engine.append_paragraph(sid, "He carried a brass lantern.")
    await engine.append_paragraph(sid, "Meera waited near the well.")
    await engine.explain(sid, capture_llm)
    await engine.explain(sid, capture_llm, new_text="Meera waved back.")

    assert len(captured_payloads) == 3
    assert captured_payloads[0]["trailing_context_read_only"] == []
    assert captured_payloads[0]["newly_read_sentences"] == [
        {"id": "s1", "text": "Ravi entered the gate."}
    ]
    assert captured_payloads[1]["trailing_context_read_only"] == [
        {"id": "s1", "text": "Ravi entered the gate."}
    ]
    assert captured_payloads[1]["newly_read_sentences"] == [
        {"id": "s2", "text": "He carried a brass lantern."},
        {"id": "s3", "text": "Meera waited near the well."},
    ]
    assert captured_payloads[2]["trailing_context_read_only"] == [
        {"id": "s2", "text": "He carried a brass lantern."},
        {"id": "s3", "text": "Meera waited near the well."},
    ]
    assert captured_payloads[2]["newly_read_sentences"] == [
        {"id": "s4", "text": "Meera waved back."}
    ]
    assert isinstance(captured_payloads[2]["unlinked_cooccurring_pairs"], list)


def test_find_unlinked_cooccurring_pairs_same_window_and_outside() -> None:
    engine = StoryEngine()
    session = engine.get_session("session-cooccur-01")
    session.all_characters = {
        "c1": StoryCharacter(id="c1", canonical_name="Ravi", aliases=[], uncertain=False, short_bio=""),
        "c2": StoryCharacter(id="c2", canonical_name="Meera", aliases=[], uncertain=False, short_bio=""),
        "c3": StoryCharacter(id="c3", canonical_name="Asha", aliases=[], uncertain=False, short_bio=""),
    }
    session.read_sentences = [
        ReadSentence(id="s1", text="Ravi met Meera."),
        ReadSentence(id="s2", text="Wind blew softly."),
        ReadSentence(id="s3", text="Meera ran past."),
        ReadSentence(id="s4", text="Silence fell."),
        ReadSentence(id="s5", text="Asha arrived alone."),
    ]
    pairs = _find_unlinked_cooccurring_pairs(session, window_sentences=2, max_pairs=6)
    # Ravi (s1) & Meera (s1, s3): same sentence + distance 2.
    # Meera (s3) & Asha (s5): exact boundary distance 2.
    # Ravi (s1) & Asha (s5): distance 4 > window_sentences=2, excluded.
    assert pairs == [
        {
            "from_id": "c1",
            "from_name": "Ravi",
            "to_id": "c2",
            "to_name": "Meera",
            "cooccurrence_count": 2,
            "shared_sentence_ids": ["s1", "s3"],
        },
        {
            "from_id": "c2",
            "from_name": "Meera",
            "to_id": "c3",
            "to_name": "Asha",
            "cooccurrence_count": 1,
            "shared_sentence_ids": ["s3", "s5"],
        },
    ]
    # Edge cases: empty/too-few/non-positive limits return [].
    assert _find_unlinked_cooccurring_pairs(session, window_sentences=2, max_pairs=0) == []
    assert _find_unlinked_cooccurring_pairs(session, window_sentences=-1, max_pairs=6) == []
    empty_session = engine.get_session("session-cooccur-empty")
    assert _find_unlinked_cooccurring_pairs(empty_session) == []


def test_find_unlinked_cooccurring_pairs_dialogue_quote_boost() -> None:
    def run_with_lines(first: str, second: str) -> int:
        engine = StoryEngine()
        session = engine.get_session("session-quotes-01")
        session.all_characters = {
            "c1": StoryCharacter(id="c1", canonical_name="Ravi", aliases=[], uncertain=False, short_bio=""),
            "c2": StoryCharacter(id="c2", canonical_name="Meera", aliases=[], uncertain=False, short_bio=""),
        }
        session.read_sentences = [
            ReadSentence(id="s1", text=first),
            ReadSentence(id="s2", text=second),
        ]
        pairs = _find_unlinked_cooccurring_pairs(session, window_sentences=2)
        assert len(pairs) == 1
        return pairs[0]["cooccurrence_count"]

    assert run_with_lines("Ravi spoke softly.", "Meera nodded.") == 1
    assert run_with_lines('Ravi said "Wait."', "Meera nodded.") == 1
    assert run_with_lines('Ravi said "Wait."', 'Meera replied "Coming."') == 2
    assert run_with_lines("Ravi said \u201cWait.\u201d", "Meera replied \u201cComing.\u201d") == 2
    assert run_with_lines("Ravi said 'Wait.'", "Meera replied 'Coming.'") == 2


def test_find_unlinked_cooccurring_pairs_ignores_pronoun_aliases() -> None:
    engine = StoryEngine()
    session = engine.get_session("session-pronouns-01")
    session.all_characters = {
        "c1": StoryCharacter(
            id="c1",
            canonical_name="Ravi",
            aliases=["he", "वह", "usne"],
            uncertain=False,
            short_bio="",
        ),
        "c2": StoryCharacter(
            id="c2",
            canonical_name="Meera",
            aliases=["she", "Didi"],
            uncertain=False,
            short_bio="",
        ),
    }
    session.read_sentences = [
        ReadSentence(id="s1", text="He walked while she watched."),
        ReadSentence(id="s2", text="वह बोला और usne सुना।"),
    ]
    assert _find_unlinked_cooccurring_pairs(session) == []

    session.read_sentences.append(ReadSentence(id="s3", text="Ravi called Didi."))
    pairs = _find_unlinked_cooccurring_pairs(session)
    assert len(pairs) == 1
    assert (pairs[0]["from_id"], pairs[0]["to_id"]) == ("c1", "c2")
    assert pairs[0]["shared_sentence_ids"] == ["s3"]


def test_find_unlinked_cooccurring_pairs_skips_explicit_and_caps_max_pairs() -> None:
    engine = StoryEngine()
    session = engine.get_session("session-explicit-cap-01")
    session.all_characters = {
        "c1": StoryCharacter(id="c1", canonical_name="Ravi", aliases=[], uncertain=False, short_bio=""),
        "c2": StoryCharacter(id="c2", canonical_name="Meera", aliases=[], uncertain=False, short_bio=""),
        "c3": StoryCharacter(id="c3", canonical_name="Asha", aliases=[], uncertain=False, short_bio=""),
        "c4": StoryCharacter(id="c4", canonical_name="Dev", aliases=[], uncertain=False, short_bio=""),
    }
    session.all_relationships = {
        ("c1", "c2"): StoryRelationship(**{"from": "c1", "to": "c2", "label": "friend", "status": "explicit"}),
        ("c3", "c2"): StoryRelationship(**{"from": "c3", "to": "c2", "label": "sister", "status": "explicit"}),
        ("c1", "c3"): StoryRelationship(
            **{"from": "c1", "to": "c3", "label": "ally", "status": "inferred", "confidence": 0.6}
        ),
    }
    session.read_sentences = [
        ReadSentence(id="s1", text="Ravi Meera Asha Dev."),
        ReadSentence(id="s2", text="Ravi Asha Dev."),
    ]
    pairs = _find_unlinked_cooccurring_pairs(session, window_sentences=0, max_pairs=2)
    assert [(p["from_id"], p["to_id"], p["cooccurrence_count"]) for p in pairs] == [
        ("c1", "c3", 2),
        ("c1", "c4", 2),
    ]
    all_pairs = _find_unlinked_cooccurring_pairs(session, window_sentences=0, max_pairs=10)
    pair_keys = {(p["from_id"], p["to_id"]) for p in all_pairs}
    assert ("c1", "c2") not in pair_keys
    assert ("c2", "c3") not in pair_keys
    assert ("c1", "c3") in pair_keys
    assert ("c2", "c4") in pair_keys


def test_apply_patch_drops_invented_evidence_and_preserves_char_metadata() -> None:
    engine = StoryEngine()
    session = engine.get_session("session-evidence-01")
    session.read_sentences = [
        ReadSentence(id="s1", text="Ravi opened the gate."),
        ReadSentence(id="s2", text="Meera handed him a key."),
    ]
    engine.apply_patch(
        session,
        LlmStoryPatch(
            upsert_characters=[
                StoryCharacter(
                    id="c1",
                    canonical_name="Ravi",
                    aliases=[],
                    uncertain=False,
                    short_bio="Boy",
                    scene_location="Gate",
                    evidence_sentence_ids=["s1", "fake-99", "s1", "s2"],
                ),
                StoryCharacter(
                    id="c2",
                    canonical_name="Meera",
                    aliases=[],
                    uncertain=False,
                    short_bio="Girl",
                    evidence_sentence_ids=["invented-1"],
                ),
            ],
            add_relationships=[
                StoryRelationship(
                    **{
                        "from": "c1",
                        "to": "c2",
                        "label": "met",
                        "status": "explicit",
                        "evidence_sentence_ids": ["fake-1", "s2", "s2", "s1"],
                    }
                )
            ],
            add_events=[],
            summary_lines=[],
        ),
    )
    assert session.all_characters["c1"].evidence_sentence_ids == ["s1", "s2"]
    assert session.all_characters["c1"].scene_location == "Gate"
    assert session.all_characters["c2"].evidence_sentence_ids == []
    assert session.all_relationships[("c1", "c2")].evidence_sentence_ids == ["s2", "s1"]

    # Follow-up patch omitting scene_location and citing only fake IDs preserves existing metadata.
    engine.apply_patch(
        session,
        LlmStoryPatch(
            upsert_characters=[
                StoryCharacter(
                    id="c1",
                    canonical_name="Ravi",
                    aliases=[],
                    uncertain=False,
                    short_bio="Brave boy",
                    scene_location=None,
                    evidence_sentence_ids=["fake-404"],
                )
            ],
            add_relationships=[],
            add_events=[],
            summary_lines=[],
        ),
    )
    assert session.all_characters["c1"].scene_location == "Gate"
    assert session.all_characters["c1"].evidence_sentence_ids == ["s1", "s2"]


def test_apply_patch_drops_low_confidence_or_ungrounded_inferred_relationships() -> None:
    engine = StoryEngine()
    session = engine.get_session("session-inferred-drop-01")
    session.read_sentences = [ReadSentence(id="s1", text="Ravi smiled at Meera.")]
    engine.apply_patch(
        session,
        LlmStoryPatch(
            upsert_characters=[
                StoryCharacter(id="c1", canonical_name="Ravi", aliases=[], uncertain=False, short_bio=""),
                StoryCharacter(id="c2", canonical_name="Meera", aliases=[], uncertain=False, short_bio=""),
                StoryCharacter(id="c3", canonical_name="Asha", aliases=[], uncertain=False, short_bio=""),
                StoryCharacter(id="c4", canonical_name="Dev", aliases=[], uncertain=False, short_bio=""),
            ],
            add_relationships=[
                # Confidence below 0.40 -> dropped.
                StoryRelationship(
                    **{
                        "from": "c1",
                        "to": "c2",
                        "label": "trusts",
                        "status": "inferred",
                        "confidence": 0.39,
                        "evidence_sentence_ids": ["s1"],
                    }
                ),
                # Empty evidence when sentences exist -> dropped.
                StoryRelationship(
                    **{
                        "from": "c1",
                        "to": "c3",
                        "label": "knows",
                        "status": "inferred",
                        "confidence": 0.90,
                        "evidence_sentence_ids": [],
                    }
                ),
                # Only invented evidence when sentences exist -> dropped.
                StoryRelationship(
                    **{
                        "from": "c1",
                        "to": "c4",
                        "label": "fears",
                        "status": "inferred",
                        "confidence": 0.85,
                        "evidence_sentence_ids": ["s999"],
                    }
                ),
                # Exact threshold 0.40 with valid evidence -> kept.
                StoryRelationship(
                    **{
                        "from": "c2",
                        "to": "c3",
                        "label": "helps",
                        "status": "inferred",
                        "confidence": 0.40,
                        "evidence_sentence_ids": ["s1"],
                    }
                ),
            ],
            add_events=[],
            summary_lines=[],
        ),
    )
    assert ("c1", "c2") not in session.all_relationships
    assert ("c1", "c3") not in session.all_relationships
    assert ("c1", "c4") not in session.all_relationships
    assert ("c2", "c3") in session.all_relationships


def test_apply_patch_prevents_downgrade_and_promotes_or_upgrades_edges() -> None:
    engine = StoryEngine()
    session = engine.get_session("session-promote-01")
    session.read_sentences = [
        ReadSentence(id="s1", text="Ravi and Meera are siblings."),
        ReadSentence(id="s2", text="Meera nodded to Asha."),
    ]
    engine.apply_patch(
        session,
        LlmStoryPatch(
            upsert_characters=[
                StoryCharacter(id="c1", canonical_name="Ravi", aliases=[], uncertain=False, short_bio=""),
                StoryCharacter(id="c2", canonical_name="Meera", aliases=[], uncertain=False, short_bio=""),
                StoryCharacter(id="c3", canonical_name="Asha", aliases=[], uncertain=False, short_bio=""),
            ],
            add_relationships=[
                StoryRelationship(
                    **{
                        "from": "c1",
                        "to": "c2",
                        "label": "brother",
                        "status": "explicit",
                        "confidence": 1.0,
                        "evidence_sentence_ids": ["s1"],
                    }
                ),
                StoryRelationship(
                    **{
                        "from": "c2",
                        "to": "c3",
                        "label": "knows",
                        "status": "inferred",
                        "confidence": 0.50,
                        "basis": "shared nod",
                        "evidence_sentence_ids": ["s2"],
                    }
                ),
            ],
            add_events=[],
            summary_lines=[],
        ),
    )

    # Attempt explicit -> inferred downgrade on (c1, c2) and lower-confidence inferred on (c2, c3).
    engine.apply_patch(
        session,
        LlmStoryPatch(
            upsert_characters=[],
            add_relationships=[
                StoryRelationship(
                    **{
                        "from": "c1",
                        "to": "c2",
                        "label": "stranger",
                        "status": "inferred",
                        "confidence": 0.95,
                        "evidence_sentence_ids": ["s1"],
                    }
                ),
                StoryRelationship(
                    **{
                        "from": "c2",
                        "to": "c3",
                        "label": "rival",
                        "status": "inferred",
                        "confidence": 0.45,
                        "evidence_sentence_ids": ["s1"],
                    }
                ),
            ],
            add_events=[],
            summary_lines=[],
        ),
    )
    assert session.all_relationships[("c1", "c2")].status == "explicit"
    assert session.all_relationships[("c1", "c2")].label == "brother"
    assert session.all_relationships[("c2", "c3")].confidence == 0.50
    assert session.all_relationships[("c2", "c3")].label == "knows"

    # Upgrade inferred -> inferred on higher confidence.
    engine.apply_patch(
        session,
        LlmStoryPatch(
            upsert_characters=[],
            add_relationships=[
                StoryRelationship(
                    **{
                        "from": "c2",
                        "to": "c3",
                        "label": "trusted friend",
                        "status": "inferred",
                        "confidence": 0.75,
                        "evidence_sentence_ids": ["s1"],
                    }
                )
            ],
            add_events=[],
            summary_lines=[],
        ),
    )
    upgraded = session.all_relationships[("c2", "c3")]
    assert upgraded.status == "inferred"
    assert upgraded.confidence == 0.75
    assert upgraded.label == "trusted friend"
    assert upgraded.basis == "shared nod"
    assert upgraded.evidence_sentence_ids == ["s2", "s1"]

    # Promote inferred -> explicit.
    engine.apply_patch(
        session,
        LlmStoryPatch(
            upsert_characters=[],
            add_relationships=[
                StoryRelationship(
                    **{
                        "from": "c2",
                        "to": "c3",
                        "label": "sister",
                        "status": "explicit",
                        "confidence": 1.0,
                        "evidence_sentence_ids": ["s2"],
                    }
                )
            ],
            add_events=[],
            summary_lines=[],
        ),
    )
    promoted = session.all_relationships[("c2", "c3")]
    assert promoted.status == "explicit"
    assert promoted.confidence == 1.0
    assert promoted.label == "sister"
    assert promoted.evidence_sentence_ids == ["s2", "s1"]


def test_apply_patch_invalidate_relationships_respects_status() -> None:
    engine = StoryEngine()
    session = engine.get_session("session-invalidate-01")
    session.read_sentences = [ReadSentence(id="s1", text="Plot twist revealed.")]
    engine.apply_patch(
        session,
        LlmStoryPatch(
            upsert_characters=[
                StoryCharacter(id="c1", canonical_name="Ravi", aliases=[], uncertain=False, short_bio=""),
                StoryCharacter(id="c2", canonical_name="Meera", aliases=[], uncertain=False, short_bio=""),
                StoryCharacter(id="c3", canonical_name="Asha", aliases=[], uncertain=False, short_bio=""),
                StoryCharacter(id="c4", canonical_name="Dev", aliases=[], uncertain=False, short_bio=""),
            ],
            add_relationships=[
                StoryRelationship(**{"from": "c1", "to": "c2", "label": "ally", "status": "explicit"}),
                StoryRelationship(**{"from": "c2", "to": "c1", "label": "mentor", "status": "explicit"}),
                StoryRelationship(
                    **{
                        "from": "c3",
                        "to": "c4",
                        "label": "suspects",
                        "status": "inferred",
                        "confidence": 0.6,
                        "evidence_sentence_ids": ["s1"],
                    }
                ),
                StoryRelationship(
                    **{
                        "from": "c4",
                        "to": "c3",
                        "label": "guards",
                        "status": "inferred",
                        "confidence": 0.6,
                        "evidence_sentence_ids": ["s1"],
                    }
                ),
                StoryRelationship(**{"from": "c1", "to": "c3", "label": "trusts", "status": "explicit"}),
                StoryRelationship(
                    **{
                        "from": "c3",
                        "to": "c1",
                        "label": "follows",
                        "status": "inferred",
                        "confidence": 0.7,
                        "evidence_sentence_ids": ["s1"],
                    }
                ),
            ],
            add_events=[],
            summary_lines=[],
        ),
    )

    engine.apply_patch(
        session,
        LlmStoryPatch(
            upsert_characters=[],
            invalidate_relationships=[
                RelationshipInvalidation(**{"from": "c1", "to": "c2"}),
                RelationshipInvalidation(**{"from": "c3", "to": "c4"}),
                RelationshipInvalidation(**{"from": "c1", "to": "c3"}),
            ],
            add_relationships=[
                StoryRelationship(**{"from": "c1", "to": "c2", "label": "rival", "status": "explicit"}),
            ],
            add_events=[],
            summary_lines=[],
        ),
    )
    # Reverse explicit edge on (c2, c1) survives; same-patch replacement on (c1, c2) sticks.
    assert session.all_relationships[("c2", "c1")].label == "mentor"
    assert session.all_relationships[("c1", "c2")].label == "rival"
    # Reverse inferred edges are removed for both inferred and explicit target invalidations.
    assert ("c3", "c4") not in session.all_relationships
    assert ("c4", "c3") not in session.all_relationships
    assert ("c1", "c3") not in session.all_relationships
    assert ("c3", "c1") not in session.all_relationships


@pytest.mark.asyncio
async def test_apply_patch_scene_context_merge_rebuild_and_restore() -> None:
    engine = StoryEngine()
    session = engine.get_session("session-scene-01")
    engine.apply_patch(
        session,
        LlmStoryPatch(
            upsert_characters=[],
            add_relationships=[],
            add_events=[],
            summary_lines=[],
            scene_context=SceneContext(
                location="Old Fort",
                mood_or_time="Dusk",
                key_objects=["brass key", "lantern"],
            ),
        ),
    )
    engine.apply_patch(
        session,
        LlmStoryPatch(
            upsert_characters=[],
            add_relationships=[],
            add_events=[],
            summary_lines=[],
            scene_context=SceneContext(
                location="Courtyard",
                mood_or_time=None,
                key_objects=[],
            ),
        ),
    )
    assert session.current_scene == SceneContext(
        location="Courtyard",
        mood_or_time="Dusk",
        key_objects=["brass key", "lantern"],
    )
    rebuilt = session.rebuild_active_graph()
    assert rebuilt.scene_context == session.current_scene

    restored_state = await engine.restore_session(
        "session-scene-restored-01",
        explanation_language="en-IN",
        read_paragraphs=["They reached the courtyard."],
        story_graph=rebuilt,
        locked_name_overrides={},
    )
    restored_session = engine.get_session("session-scene-restored-01")
    assert restored_session.current_scene == SceneContext(
        location="Courtyard",
        mood_or_time="Dusk",
        key_objects=["brass key", "lantern"],
    )
    assert restored_state.story_graph.scene_context == restored_session.current_scene


def test_apply_name_override_updates_scene_context_location_and_basis() -> None:
    engine = StoryEngine()
    session = engine.get_session("session-override-scene-01")
    session.read_sentences = [ReadSentence(id="s1", text="Ravi held a lantern.")]
    engine.apply_patch(
        session,
        LlmStoryPatch(
            upsert_characters=[
                StoryCharacter(
                    id="c1",
                    canonical_name="Ravi",
                    aliases=[],
                    uncertain=False,
                    short_bio="Ravi lives here.",
                    scene_location="Ravi's porch",
                    evidence_sentence_ids=["s1"],
                ),
                StoryCharacter(
                    id="c2",
                    canonical_name="Meera",
                    aliases=[],
                    uncertain=False,
                    short_bio="Friend.",
                    scene_location="Well",
                    evidence_sentence_ids=["s1"],
                ),
            ],
            add_relationships=[
                StoryRelationship(
                    **{
                        "from": "c1",
                        "to": "c2",
                        "label": "helps",
                        "status": "inferred",
                        "confidence": 0.7,
                        "basis": "Ravi handed Meera the key",
                        "evidence_sentence_ids": ["s1"],
                    }
                )
            ],
            add_events=[],
            summary_lines=[],
            scene_context=SceneContext(
                location="Ravi's hut",
                mood_or_time="Ravi's evening watch",
                key_objects=["Ravi's lantern", "key"],
            ),
        ),
    )

    graph = engine.apply_name_override(session, "Ravi", "Raavi")
    assert session.current_scene == SceneContext(
        location="Raavi's hut",
        mood_or_time="Raavi's evening watch",
        key_objects=["Raavi's lantern", "key"],
    )
    assert graph.scene_context == session.current_scene
    char_by_id = {c.id: c for c in graph.characters}
    assert char_by_id["c1"].scene_location == "Raavi's porch"
    assert session.all_characters["c1"].scene_location == "Raavi's porch"
    assert graph.relationships[0].basis == "Raavi handed Meera the key"
    assert session.all_relationships[("c1", "c2")].basis == "Raavi handed Meera the key"


def _assert_strict_object_schemas(node: object, path: str = "$") -> None:
    if isinstance(node, dict):
        node_type = node.get("type")
        is_object = (
            node_type == "object"
            or (isinstance(node_type, list) and "object" in node_type)
            or "properties" in node
        )
        if is_object:
            assert node.get("additionalProperties") is False, f"{path} missing additionalProperties: False"
        for key, value in node.items():
            _assert_strict_object_schemas(value, f"{path}.{key}")
    elif isinstance(node, list):
        for idx, item in enumerate(node):
            _assert_strict_object_schemas(item, f"{path}[{idx}]")


def test_explain_and_translate_schemas_are_strict_with_phase3_fields() -> None:
    _assert_strict_object_schemas(STORY_EXPLAIN_JSON_SCHEMA)
    _assert_strict_object_schemas(TRANSLATE_GRAPH_JSON_SCHEMA)

    explain_props = STORY_EXPLAIN_JSON_SCHEMA["properties"]
    assert "scene_context" in STORY_EXPLAIN_JSON_SCHEMA["required"]
    assert "invalidate_relationships" in STORY_EXPLAIN_JSON_SCHEMA["required"]
    assert explain_props["scene_context"]["type"] == ["object", "null"]
    assert set(explain_props["scene_context"]["properties"]) == {
        "location",
        "mood_or_time",
        "key_objects",
    }
    assert set(explain_props["invalidate_relationships"]["items"]["properties"]) == {"from", "to"}

    char_props = explain_props["upsert_characters"]["items"]["properties"]
    assert {"scene_location", "evidence_sentence_ids"} <= set(char_props)
    assert {"scene_location", "evidence_sentence_ids"} <= set(
        explain_props["upsert_characters"]["items"]["required"]
    )

    rel_schema = explain_props["add_relationships"]["items"]
    rel_props = rel_schema["properties"]
    assert {"status", "confidence", "basis", "evidence_sentence_ids"} <= set(rel_props)
    assert {"status", "confidence", "basis", "evidence_sentence_ids"} <= set(rel_schema["required"])
    assert rel_props["status"]["enum"] == ["explicit", "inferred"]
    assert rel_props["confidence"]["minimum"] == 0.0
    assert rel_props["confidence"]["maximum"] == 1.0

    translate_props = TRANSLATE_GRAPH_JSON_SCHEMA["properties"]
    assert "scene_context" in TRANSLATE_GRAPH_JSON_SCHEMA["required"]
    assert translate_props["scene_context"]["type"] == ["object", "null"]
    assert set(translate_props["scene_context"]["properties"]) == {
        "location",
        "mood_or_time",
        "key_objects",
    }
    assert "basis" in translate_props["relationships"]["items"]["properties"]
    assert "basis" in translate_props["relationships"]["items"]["required"]


@pytest.mark.asyncio
async def test_explain_phase3_payload_budget_and_prompt_rules() -> None:
    engine = StoryEngine()
    sid = "session-phase3-explain-01"
    calls: list[tuple[str, dict, dict]] = []

    async def first_turn_llm(sys_p: str, usr: str, name: str, schema: dict, model: type, **kwargs):
        calls.append((sys_p, json.loads(usr), kwargs))
        return LlmStoryPatch(
            upsert_characters=[
                StoryCharacter(
                    id="c1",
                    canonical_name="Ravi",
                    aliases=[],
                    uncertain=False,
                    short_bio="Boy",
                    evidence_sentence_ids=["s1"],
                ),
                StoryCharacter(
                    id="c2",
                    canonical_name="Meera",
                    aliases=[],
                    uncertain=False,
                    short_bio="Girl",
                    evidence_sentence_ids=["s1"],
                ),
            ],
            add_relationships=[],
            add_events=["Ravi met Meera."],
            summary_lines=["Ravi met Meera."],
            scene_context=SceneContext(
                location="Old Gate",
                mood_or_time="Evening",
                key_objects=["lantern"],
            ),
        )

    await engine.explain(
        sid,
        first_turn_llm,
        new_text="Ravi waited for Meera at the gate.",
        explanation_language="en-IN",
    )
    assert len(calls) == 1
    assert calls[0][1]["current_scene"] is None
    assert calls[0][2]["max_tokens"] == 1150

    async def second_turn_llm(sys_p: str, usr: str, name: str, schema: dict, model: type, **kwargs):
        calls.append((sys_p, json.loads(usr), kwargs))
        return LlmStoryPatch(
            upsert_characters=[],
            add_relationships=[],
            add_events=[],
            summary_lines=["Ravi seems to trust Meera."],
        )

    await engine.explain(sid, second_turn_llm, new_text='Ravi said "Come in."')
    assert len(calls) == 2

    sys_p, payload, kwargs = calls[1]
    assert kwargs["max_tokens"] == 1150
    assert payload["current_scene"] == {
        "location": "Old Gate",
        "mood_or_time": "Evening",
        "key_objects": ["lantern"],
    }
    assert payload["trailing_context_read_only"] == [
        {"id": "s1", "text": "Ravi waited for Meera at the gate."}
    ]
    assert "trailing_context" not in payload
    assert payload["newly_read_sentences"] == [{"id": "s2", "text": 'Ravi said "Come in."'}]
    assert len(payload["unlinked_cooccurring_pairs"]) == 1
    assert (
        payload["unlinked_cooccurring_pairs"][0]["from_id"],
        payload["unlinked_cooccurring_pairs"][0]["to_id"],
    ) == ("c1", "c2")

    assert "NO-SPOILER" in NO_SPOILER_RULES
    assert "HARD NO-SPOILER BOUNDARY" in NO_SPOILER_RULES
    assert "GROUNDED IN-TEXT INFERENCE" in NO_SPOILER_RULES
    assert "invalidate_relationships" in NO_SPOILER_RULES
    assert "didi" in NO_SPOILER_RULES
    assert NO_SPOILER_RULES in sys_p
    assert "trailing_context_read_only" in sys_p
    assert "hedge any inferred links" in sys_p


@pytest.mark.asyncio
async def test_who_is_includes_scene_location_relationships_and_hedging_instruction() -> None:
    engine = StoryEngine()
    sid = "session-phase3-whois-01"
    session = engine.get_session(sid)
    session.explanation_language = "en-IN"
    session.read_sentences = [
        ReadSentence(id="s1", text="Ravi waited near the gate with a secret note for Meera."),
        ReadSentence(id="s2", text="Asha called Ravi her brother."),
    ]
    engine.apply_patch(
        session,
        LlmStoryPatch(
            upsert_characters=[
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
                    evidence_sentence_ids=["s1"],
                ),
                StoryCharacter(
                    id="c3",
                    canonical_name="Asha",
                    aliases=[],
                    uncertain=False,
                    short_bio="Sister",
                    evidence_sentence_ids=["s2"],
                ),
            ],
            add_relationships=[
                StoryRelationship(
                    **{
                        "from": "c1",
                        "to": "c2",
                        "label": "trusts",
                        "status": "inferred",
                        "confidence": 0.65,
                        "basis": "shared secret note",
                        "evidence_sentence_ids": ["s1"],
                    }
                ),
                StoryRelationship(
                    **{
                        "from": "c3",
                        "to": "c1",
                        "label": "brother",
                        "status": "explicit",
                        "confidence": 1.0,
                        "basis": "stated sibling",
                        "evidence_sentence_ids": ["s2"],
                    }
                ),
                StoryRelationship(
                    **{
                        "from": "c2",
                        "to": "c3",
                        "label": "neighbor",
                        "status": "explicit",
                        "confidence": 1.0,
                        "basis": "lives next door",
                        "evidence_sentence_ids": ["s2"],
                    }
                ),
            ],
            add_events=[],
            summary_lines=[],
        ),
    )

    captured: list[tuple[str, dict]] = []

    async def capture_who(sys_p: str, usr: str, name: str, schema: dict, model: type, **kwargs):
        captured.append((sys_p, json.loads(usr)))
        return LlmWhoIsResult(
            character_id="c1",
            canonical_name="Ravi",
            found=True,
            uncertain=False,
            explanation="Ravi is at the Old Gate and seems to trust Meera.",
        )

    resp = await engine.who_is(sid, capture_who, character_ref="Ravi")
    assert resp.found is True
    assert len(captured) == 1
    sys_p, payload = captured[0]
    assert payload["matched_character"]["scene_location"] == "Old Gate"
    assert payload["matched_character"]["evidence_sentence_ids"] == ["s1"]
    connected = {(r["from"], r["to"]): r for r in payload["connected_relationships"]}
    assert set(connected) == {("c1", "c2"), ("c3", "c1")}
    assert connected[("c1", "c2")]["status"] == "inferred"
    assert connected[("c1", "c2")]["basis"] == "shared secret note"
    assert connected[("c3", "c1")]["status"] == "explicit"
    assert connected[("c3", "c1")]["basis"] == "stated sibling"
    assert "scene_location" in sys_p
    assert "connected_relationships" in sys_p
    assert "status='inferred'" in sys_p
    assert "hedged phrasing" in sys_p


@pytest.mark.asyncio
async def test_change_language_translates_scene_context_and_basis_preserving_provenance() -> None:
    engine = StoryEngine()
    sid = "session-phase3-translate-01"
    session = engine.get_session(sid)
    session.explanation_language = "en-IN"
    session.read_sentences = [ReadSentence(id="s1", text="Ravi hid the key near the fort.")]
    engine.apply_patch(
        session,
        LlmStoryPatch(
            upsert_characters=[
                StoryCharacter(
                    id="c1",
                    canonical_name="Ravi",
                    aliases=[],
                    uncertain=False,
                    short_bio="Guard",
                    scene_location="Old Fort",
                    evidence_sentence_ids=["s1"],
                ),
                StoryCharacter(
                    id="c2",
                    canonical_name="Meera",
                    aliases=[],
                    uncertain=False,
                    short_bio="Friend",
                    scene_location="Well",
                    evidence_sentence_ids=["s1"],
                ),
            ],
            add_relationships=[
                StoryRelationship(
                    **{
                        "from": "c1",
                        "to": "c2",
                        "label": "protects",
                        "status": "inferred",
                        "confidence": 0.72,
                        "basis": "hid the key for her",
                        "evidence_sentence_ids": ["s1"],
                    }
                )
            ],
            add_events=["Ravi hid the key."],
            summary_lines=["Ravi seems to protect Meera."],
            scene_context=SceneContext(
                location="Old Fort",
                mood_or_time="Dusk",
                key_objects=["brass key", "lantern"],
            ),
        ),
    )
    engine.apply_name_override(session, "Ravi", "Raavi")

    captured: list[tuple[str, dict]] = []

    async def translate_llm(sys_p: str, usr: str, name: str, schema: dict, model: type, **kwargs):
        captured.append((sys_p, json.loads(usr)))
        assert schema is TRANSLATE_GRAPH_JSON_SCHEMA
        return LlmTranslatedGraph(
            characters=[
                LlmTranslatedCharacter(id="c1", short_bio="रक्षक"),
                LlmTranslatedCharacter(id="c2", short_bio="दोस्त"),
            ],
            relationships=[
                LlmTranslatedRelationship(
                    **{
                        "from": "c1",
                        "to": "c2",
                        "label": "रक्षा करता",
                        "basis": "Ravi ने चाबी छिपाई",
                    }
                )
            ],
            events=["रवि ने चाबी छिपाई।"],
            summary_lines=["Raavi शायद मीरा की रक्षा कर रहा है।"],
            scene_context=SceneContext(
                location="पुराना किला",
                mood_or_time="शाम",
                key_objects=["पीतल की चाबी", "लालटेन"],
            ),
        )

    resp = await engine.change_language(sid, "hi-IN", translate_llm)
    assert resp.translated is True
    assert resp.explanation_language == "hi-IN"
    assert len(captured) == 1
    sys_p, payload = captured[0]
    assert payload["scene_context"] == {
        "location": "Old Fort",
        "mood_or_time": "Dusk",
        "key_objects": ["brass key", "lantern"],
    }
    assert payload["relationships"][0]["basis"] == "hid the key for her"
    assert "scene_context" in sys_p
    assert "basis" in sys_p

    rel = resp.story_graph.relationships[0]
    assert rel.label == "रक्षा करता"
    assert rel.basis == "Raavi ने चाबी छिपाई"
    assert rel.status == "inferred"
    assert rel.confidence == 0.72
    assert rel.evidence_sentence_ids == ["s1"]

    assert resp.story_graph.scene_context == SceneContext(
        location="पुराना किला",
        mood_or_time="शाम",
        key_objects=["पीतल की चाबी", "लालटेन"],
    )
    chars = {c.id: c for c in resp.story_graph.characters}
    assert chars["c1"].scene_location == "Old Fort"
    assert chars["c1"].evidence_sentence_ids == ["s1"]
    assert chars["c2"].scene_location == "Well"
    assert chars["c2"].evidence_sentence_ids == ["s1"]


def test_apply_translation_patch_falls_back_on_none_scene_and_empty_basis() -> None:
    engine = StoryEngine()
    session = engine.get_session("session-phase3-trans-fallback")
    session.read_sentences = [ReadSentence(id="s1", text="Ravi met Meera at dusk.")]
    engine.apply_patch(
        session,
        LlmStoryPatch(
            upsert_characters=[
                StoryCharacter(
                    id="c1",
                    canonical_name="Ravi",
                    aliases=[],
                    uncertain=False,
                    short_bio="Guard",
                    scene_location="Gate",
                    evidence_sentence_ids=["s1"],
                ),
                StoryCharacter(
                    id="c2",
                    canonical_name="Meera",
                    aliases=[],
                    uncertain=False,
                    short_bio="Friend",
                    evidence_sentence_ids=["s1"],
                ),
            ],
            add_relationships=[
                StoryRelationship(
                    **{
                        "from": "c1",
                        "to": "c2",
                        "label": "trusts",
                        "status": "inferred",
                        "confidence": 0.68,
                        "basis": "shared lantern",
                        "evidence_sentence_ids": ["s1"],
                    }
                )
            ],
            add_events=[],
            summary_lines=["Ravi trusts Meera."],
            scene_context=SceneContext(
                location="Gate",
                mood_or_time="Dusk",
                key_objects=["lantern"],
            ),
        ),
    )

    graph = engine.apply_translation_patch(
        session,
        LlmTranslatedGraph(
            characters=[],
            relationships=[
                LlmTranslatedRelationship(
                    **{"from": "c1", "to": "c2", "label": "   ", "basis": ""}
                )
            ],
            events=[],
            summary_lines=[],
            scene_context=None,
        ),
    )
    assert graph.scene_context == SceneContext(
        location="Gate",
        mood_or_time="Dusk",
        key_objects=["lantern"],
    )
    rel = graph.relationships[0]
    assert rel.label == "trusts"
    assert rel.basis == "shared lantern"
    assert rel.status == "inferred"
    assert rel.confidence == 0.68
    assert rel.evidence_sentence_ids == ["s1"]

    # Translation must never invent scene_context when the session had none.
    empty_scene_session = engine.get_session("session-phase3-no-scene")
    empty_scene_session.current_scene = None
    no_scene_graph = engine.apply_translation_patch(
        empty_scene_session,
        LlmTranslatedGraph(
            scene_context=SceneContext(
                location="Invented Place",
                mood_or_time="Night",
                key_objects=["ghost key"],
            )
        ),
    )
    assert no_scene_graph.scene_context is None


@pytest.mark.asyncio
async def test_change_language_triggers_when_only_scene_context_exists() -> None:
    engine = StoryEngine()
    sid = "session-phase3-scene-only"
    session = engine.get_session(sid)
    session.explanation_language = "en-IN"
    engine.apply_patch(
        session,
        LlmStoryPatch(
            upsert_characters=[],
            add_relationships=[],
            add_events=[],
            summary_lines=[],
            scene_context=SceneContext(
                location="Riverbank",
                mood_or_time="Morning",
                key_objects=["boat"],
            ),
        ),
    )

    async def translate_scene(sys_p: str, usr: str, name: str, schema: dict, model: type, **kwargs):
        return LlmTranslatedGraph(
            scene_context=SceneContext(
                location="नदी तट",
                mood_or_time="सुबह",
                key_objects=["नाव"],
            )
        )

    resp = await engine.change_language(sid, "hi-IN", translate_scene)
    assert resp.translated is True
    assert resp.story_graph.scene_context == SceneContext(
        location="नदी तट",
        mood_or_time="सुबह",
        key_objects=["नाव"],
    )
