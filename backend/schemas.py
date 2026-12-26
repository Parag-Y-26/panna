"""Strict Pydantic v2 schemas for Panna Phase 1 & Phase 2 HTTP/WebSocket contracts."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator
from pydantic_core import PydanticCustomError

MAX_KEYTERMS = 50
MAX_KEYTERM_LENGTH = 64
MAX_ACTIVE_CHARACTERS = 8
MAX_SUMMARY_LINES = 3
MAX_RELATIONSHIP_WORDS = 3
MAX_SCENE_KEY_OBJECTS = 5
MAX_SCENE_KEY_OBJECT_LENGTH = 40
SESSION_ID_MIN_LENGTH = 16
SESSION_ID_MAX_LENGTH = 128
SESSION_ID_REGEX = r"^[A-Za-z0-9_-]{16,128}$"

ExplanationLanguage = Literal[
    "hi-IN",
    "bn-IN",
    "gu-IN",
    "kn-IN",
    "ml-IN",
    "mr-IN",
    "od-IN",
    "pa-IN",
    "ta-IN",
    "te-IN",
    "en-IN",
]

TargetLanguage = Literal[
    "hi-IN",
    "bn-IN",
    "gu-IN",
    "kn-IN",
    "ml-IN",
    "mr-IN",
    "od-IN",
    "pa-IN",
    "ta-IN",
    "te-IN",
    "en-IN",
    "unsupported",
]

IntentName = Literal[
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
]

AppStateName = Literal["READING", "PAUSED", "SPEAKING", "CONFIRM_CLOSE", "RECALL"]


def utc_now_iso() -> str:
    """Return the current UTC time as an ISO-8601 string."""
    return datetime.now(UTC).isoformat()


def sanitize_keyterms(raw_terms: Iterable[str]) -> list[str]:
    """Return unique non-empty keyterms capped at 50 items and 64 chars each."""
    cleaned: list[str] = []
    seen: set[str] = set()
    for raw in raw_terms:
        if not isinstance(raw, str):
            continue
        term = raw.strip()[:MAX_KEYTERM_LENGTH].strip()
        if not term:
            continue
        key = term.casefold()
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(term)
        if len(cleaned) >= MAX_KEYTERMS:
            break
    return cleaned


DEFAULT_COMPANION_NAME = "Panna"
MAX_COMPANION_NAME_LENGTH = 32


def sanitize_companion_name(raw: str | None) -> str:
    """Trim, strip control chars/newlines, cap at 32 chars; default to 'Panna'."""
    if not isinstance(raw, str):
        return DEFAULT_COMPANION_NAME
    cleaned = "".join(ch for ch in raw if ch.isprintable() and ch not in "\r\n\t").strip()
    cleaned = " ".join(cleaned.split())[:MAX_COMPANION_NAME_LENGTH].strip()
    return cleaned or DEFAULT_COMPANION_NAME


class HealthResponse(BaseModel):
    """Response body for GET /api/health (never exposes secrets)."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["ok"] = "ok"
    has_api_key: bool
    sarvam_stt_model: Literal["saaras:v4"] = "saaras:v4"
    phase: Literal[1, 2, 3, 4] = 4


class SessionStatusResponse(BaseModel):
    """Whether a Sarvam key is available, and where it came from (never the key)."""

    model_config = ConfigDict(extra="forbid")

    configured: bool
    source: Literal["cookie", "server_env", "none"]


class SessionConfigureRequest(BaseModel):
    """Reader submits their own Sarvam API key for BYOK cookie storage."""

    model_config = ConfigDict(extra="forbid")

    api_key: str = Field(min_length=8, max_length=256)


class TranscriptEvent(BaseModel):
    """Streaming transcript event sent over WS /ws/stt."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["partial", "final"]
    text: str
    pause_ms: int = Field(ge=0)
    language_code: str | None = None
    language_probability: float | None = Field(default=None, ge=0.0, le=1.0)
    timestamp: str = Field(default_factory=utc_now_iso)


class StatusEvent(BaseModel):
    """Connection status event sent over WS /ws/stt."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["status"] = "status"
    status: Literal["connected", "reconnecting", "error"]
    message: str | None = None
    timestamp: str = Field(default_factory=utc_now_iso)


class ErrorEvent(BaseModel):
    """Structured error event sent over WS /ws/stt."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["error"] = "error"
    code: str
    message: str
    timestamp: str = Field(default_factory=utc_now_iso)


class KeytermsControl(BaseModel):
    """Client control frame requesting a mid-session keyterm update."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["update_keyterms"]
    keyterms: list[str]
    language_code: str | None = Field(default=None, max_length=16)

    @field_validator("keyterms", mode="before")
    @classmethod
    def _validate_and_sanitize_keyterms(cls, value: object) -> list[str]:
        if not isinstance(value, list):
            raise TypeError("keyterms must be a list of strings")
        str_items = [item for item in value if isinstance(item, str)]
        if len(str_items) != len(value):
            raise ValueError("keyterms entries must be strings")
        return sanitize_keyterms(str_items)


class SttConfigControl(BaseModel):
    """Client control frame requesting a mid-session saaras:v4 config.update."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["update_stt_config"]
    language_code: str | None = Field(default=None, max_length=16)
    mode: Literal["codemix", "transcribe"] | None = None


class InitControl(BaseModel):
    """First client control frame on WS /ws/stt carrying session_id and optional keyterms."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["init"]
    session_id: str = Field(
        min_length=SESSION_ID_MIN_LENGTH,
        max_length=SESSION_ID_MAX_LENGTH,
        pattern=SESSION_ID_REGEX,
    )
    keyterms: list[str] = Field(default_factory=list)
    language_code: str | None = Field(default=None, max_length=16)
    mode: Literal["codemix", "transcribe"] | None = None

    @field_validator("keyterms", mode="before")
    @classmethod
    def _validate_and_sanitize_init_keyterms(cls, value: object) -> list[str]:
        if value is None:
            return []
        if not isinstance(value, list):
            raise TypeError("keyterms must be a list of strings")
        str_items = [item for item in value if isinstance(item, str)]
        if len(str_items) != len(value):
            raise ValueError("keyterms entries must be strings")
        return sanitize_keyterms(str_items)


class PingControl(BaseModel):
    """Client keepalive frame."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["ping"]


# ---------------- Phase 2: Intent Routing ----------------


class IntentRequest(BaseModel):
    """Request body for POST /api/intent."""

    model_config = ConfigDict(extra="forbid")

    session_id: str = Field(
        min_length=SESSION_ID_MIN_LENGTH,
        max_length=SESSION_ID_MAX_LENGTH,
        pattern=SESSION_ID_REGEX,
    )
    current_sentence: str = Field(min_length=1, max_length=2000)
    previous_two_sentences: list[str] = Field(default_factory=list, max_length=2)
    recent_context: list[str] = Field(default_factory=list, max_length=10)
    pause_ms: int = Field(default=0, ge=0)
    app_state: AppStateName = "READING"
    known_characters: list[str] | None = Field(default=None, max_length=32)
    detected_language: str | None = Field(default=None, max_length=16)
    language_probability: float | None = Field(default=None, ge=0.0, le=1.0)
    companion_name: str = Field(default=DEFAULT_COMPANION_NAME, max_length=64)

    @field_validator("companion_name", mode="before")
    @classmethod
    def _sanitize_companion_name(cls, value: object) -> str:
        return sanitize_companion_name(value if isinstance(value, str) else None)

    @field_validator("current_sentence")
    @classmethod
    def _strip_current_sentence(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("current_sentence must not be empty")
        return stripped

    @field_validator("previous_two_sentences")
    @classmethod
    def _strip_previous_sentences(cls, value: list[str]) -> list[str]:
        return [item.strip()[:2000] for item in value if isinstance(item, str) and item.strip()][-2:]

    @field_validator("recent_context")
    @classmethod
    def _strip_recent_context(cls, value: list[str]) -> list[str]:
        return [item.strip()[:500] for item in value if isinstance(item, str) and item.strip()][-3:]


class IntentResponse(BaseModel):
    """Response body for POST /api/intent."""

    model_config = ConfigDict(extra="forbid")

    intent: IntentName
    raw_intent: IntentName
    confidence: float = Field(ge=0.0, le=1.0)
    threshold: float = Field(ge=0.0, le=1.0)
    used_fallback: bool
    probabilities: dict[str, float]
    target_language: TargetLanguage | None = None
    target_language_confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    target_character: str | None = None
    target_character_id: str | None = None
    target_character_confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    detected_language: str | None = None
    language_probability: float | None = Field(default=None, ge=0.0, le=1.0)


# ---------------- Phase 2: Incremental Story Engine ----------------


class SceneContext(BaseModel):
    """Lightweight grounding context for the current scene."""

    model_config = ConfigDict(extra="forbid")

    location: str | None = Field(default=None, max_length=80)
    mood_or_time: str | None = Field(default=None, max_length=80)
    key_objects: list[str] = Field(default_factory=list, max_length=MAX_SCENE_KEY_OBJECTS)

    @field_validator("key_objects", mode="before")
    @classmethod
    def _validate_key_objects(cls, value: object) -> list[str]:
        if not isinstance(value, list):
            raise PydanticCustomError("list_type", "key_objects must be a list of strings")
        cleaned: list[str] = []
        for item in value:
            if not isinstance(item, str):
                raise PydanticCustomError("string_type", "key_objects entries must be strings")
            trimmed = item.strip()
            if not trimmed:
                continue
            if len(trimmed) > MAX_SCENE_KEY_OBJECT_LENGTH:
                raise ValueError(
                    f"key_objects entries must be at most {MAX_SCENE_KEY_OBJECT_LENGTH} characters"
                )
            cleaned.append(trimmed)
        return cleaned


class StoryCharacter(BaseModel):
    """One character circle inside the incremental story graph."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=64)
    canonical_name: str = Field(min_length=1, max_length=80)
    aliases: list[str] = Field(default_factory=list)
    uncertain: bool = False
    short_bio: str = Field(default="", max_length=280)
    scene_location: str | None = Field(default=None, max_length=80)
    evidence_sentence_ids: list[str] = Field(default_factory=list)


class StoryRelationship(BaseModel):
    """Directed or undirected relationship edge with a 1-3 word label."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    source: str = Field(alias="from", min_length=1, max_length=64)
    target: str = Field(alias="to", min_length=1, max_length=64)
    label: str = Field(min_length=1, max_length=64)
    status: Literal["explicit", "inferred"] = "explicit"
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    basis: str = Field(default="", max_length=120)
    evidence_sentence_ids: list[str] = Field(default_factory=list)


class RelationshipInvalidation(BaseModel):
    """Reference to a previously recorded relationship edge that is now invalid."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    source: str = Field(alias="from", min_length=1, max_length=64)
    target: str = Field(alias="to", min_length=1, max_length=64)


class StoryGraph(BaseModel):
    """Incremental story graph returned by Sarvam-105B endpoints."""

    model_config = ConfigDict(extra="forbid")

    characters: list[StoryCharacter] = Field(default_factory=list)
    relationships: list[StoryRelationship] = Field(default_factory=list)
    events: list[str] = Field(default_factory=list)
    summary_lines: list[str] = Field(default_factory=list)
    archived_character_count: int = Field(default=0, ge=0)
    scene_context: SceneContext | None = None


class StoryParagraphRequest(BaseModel):
    """Append a confirmed story line/paragraph to the session transcript."""

    model_config = ConfigDict(extra="forbid")

    session_id: str = Field(
        min_length=SESSION_ID_MIN_LENGTH,
        max_length=SESSION_ID_MAX_LENGTH,
        pattern=SESSION_ID_REGEX,
    )
    text: str = Field(min_length=1, max_length=4000)
    pause_ms: int = Field(default=0, ge=0)
    sentence_id: str | None = Field(default=None, min_length=1, max_length=64)

    @field_validator("text")
    @classmethod
    def _strip_text(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("text must not be empty")
        return stripped


class StoryLanguageRequest(BaseModel):
    """Explicitly request changing the persistent explanation language for a session."""

    model_config = ConfigDict(extra="forbid")

    session_id: str = Field(
        min_length=SESSION_ID_MIN_LENGTH,
        max_length=SESSION_ID_MAX_LENGTH,
        pattern=SESSION_ID_REGEX,
    )
    explanation_language: str = Field(min_length=1, max_length=64)


class StoryLanguageResponse(BaseModel):
    """Response body for POST /api/story/language (never mutates on unsupported requests)."""

    model_config = ConfigDict(extra="forbid")

    session_id: str
    supported: bool
    changed: bool
    translated: bool = False
    explanation_language: ExplanationLanguage
    requested_language: str
    polite_message: str | None = None
    story_graph: StoryGraph
    locked_name_overrides: dict[str, str]
    keyterms: list[str]
    recovered_from_error: bool = False
    warning: str | None = None


class StoryExplainRequest(BaseModel):
    """Request body for POST /api/story/explain."""

    model_config = ConfigDict(extra="forbid")

    session_id: str = Field(
        min_length=SESSION_ID_MIN_LENGTH,
        max_length=SESSION_ID_MAX_LENGTH,
        pattern=SESSION_ID_REGEX,
    )
    new_text: str | None = Field(default=None, max_length=8000)
    explanation_language: ExplanationLanguage | None = None
    app_state: AppStateName = "READING"
    companion_name: str = Field(default=DEFAULT_COMPANION_NAME, max_length=64)

    @field_validator("companion_name", mode="before")
    @classmethod
    def _sanitize_companion_name(cls, value: object) -> str:
        return sanitize_companion_name(value if isinstance(value, str) else None)


class StoryExplainResponse(BaseModel):
    """Response body for POST /api/story/explain."""

    model_config = ConfigDict(extra="forbid")

    session_id: str
    explanation_language: ExplanationLanguage
    story_graph: StoryGraph
    locked_name_overrides: dict[str, str]
    keyterms: list[str]
    newly_processed_text: str
    recovered_from_error: bool = False
    warning: str | None = None


class StoryWhoIsRequest(BaseModel):
    """Request body for POST /api/story/who-is."""

    model_config = ConfigDict(extra="forbid")

    session_id: str = Field(
        min_length=SESSION_ID_MIN_LENGTH,
        max_length=SESSION_ID_MAX_LENGTH,
        pattern=SESSION_ID_REGEX,
    )
    character: str = Field(min_length=1, max_length=120)
    utterance: str | None = Field(default=None, max_length=1000)
    companion_name: str = Field(default=DEFAULT_COMPANION_NAME, max_length=64)

    @field_validator("companion_name", mode="before")
    @classmethod
    def _sanitize_companion_name(cls, value: object) -> str:
        return sanitize_companion_name(value if isinstance(value, str) else None)


class StoryWhoIsResponse(BaseModel):
    """Response body for POST /api/story/who-is."""

    model_config = ConfigDict(extra="forbid")

    session_id: str
    character_id: str | None = None
    canonical_name: str | None = None
    found: bool
    uncertain: bool = False
    explanation: str
    explanation_language: ExplanationLanguage


class StoryFixNameRequest(BaseModel):
    """Request body for POST /api/story/fix-name."""

    model_config = ConfigDict(extra="forbid")

    session_id: str = Field(
        min_length=SESSION_ID_MIN_LENGTH,
        max_length=SESSION_ID_MAX_LENGTH,
        pattern=SESSION_ID_REGEX,
    )
    utterance: str = Field(min_length=1, max_length=1000)

    @field_validator("utterance")
    @classmethod
    def _strip_utterance(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("utterance must not be empty")
        return stripped


class StoryFixNameResponse(BaseModel):
    """Response body for POST /api/story/fix-name."""

    model_config = ConfigDict(extra="forbid")

    session_id: str
    old_name: str
    corrected_name: str
    story_graph: StoryGraph
    locked_name_overrides: dict[str, str]
    keyterms: list[str]
    pushed_to_stt: bool
    pronunciation_hint: str | None = None


class StoryStateResponse(BaseModel):
    """Snapshot response for session paragraph/language helpers."""

    model_config = ConfigDict(extra="forbid")

    session_id: str
    explanation_language: ExplanationLanguage
    paragraph_count: int
    story_graph: StoryGraph
    locked_name_overrides: dict[str, str]
    keyterms: list[str]


class StoryRestoreRequest(BaseModel):
    """Rehydrate a backend session from the client's saved text-only chapter state."""

    model_config = ConfigDict(extra="forbid")

    session_id: str = Field(
        min_length=SESSION_ID_MIN_LENGTH,
        max_length=SESSION_ID_MAX_LENGTH,
        pattern=SESSION_ID_REGEX,
    )
    explanation_language: ExplanationLanguage = "hi-IN"
    read_paragraphs: list[str] = Field(default_factory=list, max_length=200)
    sentence_ids: list[str] = Field(default_factory=list, max_length=200)
    story_graph: StoryGraph = Field(default_factory=StoryGraph)
    locked_name_overrides: dict[str, str] = Field(default_factory=dict)


# ---------------- Internal LLM Strict Output Schemas ----------------


class LlmStoryPatch(BaseModel):
    """Delta JSON structure returned by Sarvam-105B for incremental explain.

    Only incremental changes from the unread slice are returned (never regenerating
    unchanged characters, edges, or prior events).
    """

    model_config = ConfigDict(extra="ignore")

    upsert_characters: list[StoryCharacter] = Field(default_factory=list)
    add_relationships: list[StoryRelationship] = Field(default_factory=list)
    invalidate_relationships: list[RelationshipInvalidation] = Field(default_factory=list)
    add_events: list[str] = Field(default_factory=list)
    summary_lines: list[str] = Field(default_factory=list)
    scene_context: SceneContext | None = None


class LlmWhoIsResult(BaseModel):
    """Validated JSON structure returned by Sarvam-105B for who-is."""

    model_config = ConfigDict(extra="ignore")

    character_id: str | None = None
    canonical_name: str | None = None
    found: bool = False
    uncertain: bool = False
    explanation: str = Field(min_length=1, max_length=1200)


class LlmFixNameResult(BaseModel):
    """Validated JSON structure returned by Sarvam-105B for fix-name extraction."""

    model_config = ConfigDict(extra="ignore")

    old_name: str = Field(min_length=1, max_length=80)
    corrected_name: str = Field(min_length=1, max_length=80)
    pronunciation_hint: str | None = Field(default=None, max_length=120)


class LlmTranslatedCharacter(BaseModel):
    """Translated bio for one existing character ID (cannot rename locked IDs)."""

    model_config = ConfigDict(extra="ignore")

    id: str = Field(min_length=1, max_length=64)
    short_bio: str = Field(default="", max_length=280)


class LlmTranslatedRelationship(BaseModel):
    """Translated 1-3 word label for one existing relationship edge."""

    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    source: str = Field(alias="from", min_length=1, max_length=64)
    target: str = Field(alias="to", min_length=1, max_length=64)
    label: str = Field(min_length=1, max_length=64)
    basis: str = Field(default="", max_length=120)


class LlmTranslatedGraph(BaseModel):
    """Strict JSON output from Sarvam-105B when redrawing an existing map in a new language."""

    model_config = ConfigDict(extra="ignore")

    characters: list[LlmTranslatedCharacter] = Field(default_factory=list)
    relationships: list[LlmTranslatedRelationship] = Field(default_factory=list)
    events: list[str] = Field(default_factory=list)
    summary_lines: list[str] = Field(default_factory=list)
    scene_context: SceneContext | None = None


# ---------------- Phase 4: Bulbul TTS, Close Confirmation & Recall ----------------


class TtsRequest(BaseModel):
    """Request body for POST /api/tts using bulbul:v4-flash."""

    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=5000)
    language_code: ExplanationLanguage = "hi-IN"
    pace: float = Field(default=0.95, ge=0.5, le=2.0)
    # Optional native-script phonetic hints for corrected names: {display_name: spoken_hint}.
    pronunciation_hints: dict[str, str] = Field(default_factory=dict)

    @field_validator("text")
    @classmethod
    def _strip_tts_text(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("text must not be empty")
        return stripped


class ConfirmCloseRequest(BaseModel):
    """Request body for POST /api/intent/confirm-close."""

    model_config = ConfigDict(extra="forbid")

    session_id: str = Field(
        min_length=SESSION_ID_MIN_LENGTH,
        max_length=SESSION_ID_MAX_LENGTH,
        pattern=SESSION_ID_REGEX,
    )
    utterance: str = Field(min_length=1, max_length=1000)

    @field_validator("utterance")
    @classmethod
    def _strip_confirm_utterance(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("utterance must not be empty")
        return stripped


class ConfirmCloseResponse(BaseModel):
    """Decision for whether the reader confirmed closing the book."""

    model_config = ConfigDict(extra="forbid")

    decision: Literal["yes", "no", "unclear"]
    confidence: float = Field(ge=0.0, le=1.0)
    explanation_language: ExplanationLanguage


class RecallStartRequest(BaseModel):
    """Request body for POST /api/story/recall/start."""

    model_config = ConfigDict(extra="forbid")

    session_id: str = Field(
        min_length=SESSION_ID_MIN_LENGTH,
        max_length=SESSION_ID_MAX_LENGTH,
        pattern=SESSION_ID_REGEX,
    )
    companion_name: str = Field(default=DEFAULT_COMPANION_NAME, max_length=64)

    @field_validator("companion_name", mode="before")
    @classmethod
    def _sanitize_companion_name(cls, value: object) -> str:
        return sanitize_companion_name(value if isinstance(value, str) else None)


class RecallStartResponse(BaseModel):
    """Three short spoiler-free recall questions strictly from read paragraphs."""

    model_config = ConfigDict(extra="forbid")

    session_id: str
    explanation_language: ExplanationLanguage
    has_story: bool
    questions: list[str]
    closing_message: str
    recovered_from_error: bool = False


class RecallFeedbackRequest(BaseModel):
    """Request body for POST /api/story/recall/feedback."""

    model_config = ConfigDict(extra="forbid")

    session_id: str = Field(
        min_length=SESSION_ID_MIN_LENGTH,
        max_length=SESSION_ID_MAX_LENGTH,
        pattern=SESSION_ID_REGEX,
    )
    question: str = Field(min_length=1, max_length=600)
    answer: str = Field(min_length=1, max_length=1200)
    question_index: int = Field(ge=0, le=2)
    companion_name: str = Field(default=DEFAULT_COMPANION_NAME, max_length=64)

    @field_validator("companion_name", mode="before")
    @classmethod
    def _sanitize_companion_name(cls, value: object) -> str:
        return sanitize_companion_name(value if isinstance(value, str) else None)


class RecallFeedbackResponse(BaseModel):
    """Concise, warm 1-sentence spoken feedback for one recall answer."""

    model_config = ConfigDict(extra="forbid")

    session_id: str
    explanation_language: ExplanationLanguage
    question_index: int
    feedback: str
    is_last: bool
    correct: bool = True
    evidence_sentence_id: str | None = None
    recovered_from_error: bool = False


class DefineWordRequest(BaseModel):
    """Request body for POST /api/story/define-word."""

    model_config = ConfigDict(extra="forbid")

    session_id: str = Field(
        min_length=SESSION_ID_MIN_LENGTH,
        max_length=SESSION_ID_MAX_LENGTH,
        pattern=SESSION_ID_REGEX,
    )
    word: str | None = Field(default=None, max_length=120)
    utterance: str | None = Field(default=None, max_length=1000)
    target_language: ExplanationLanguage | None = None
    companion_name: str = Field(default=DEFAULT_COMPANION_NAME, max_length=64)

    @field_validator("companion_name", mode="before")
    @classmethod
    def _sanitize_companion_name(cls, value: object) -> str:
        return sanitize_companion_name(value if isinstance(value, str) else None)


class DefineWordResponse(BaseModel):
    """Spoken word-meaning response grounded only in the sentence just read aloud."""

    model_config = ConfigDict(extra="forbid")

    session_id: str
    word: str
    meaning: str
    explanation_language: ExplanationLanguage
    sentence_id: str | None = None
    recovered_from_error: bool = False


class StoryResetRequest(BaseModel):
    """Request body for POST /api/story/reset when closing back to BookCover."""

    model_config = ConfigDict(extra="forbid")

    session_id: str = Field(
        min_length=SESSION_ID_MIN_LENGTH,
        max_length=SESSION_ID_MAX_LENGTH,
        pattern=SESSION_ID_REGEX,
    )
    keep_language: bool = True


class LlmRecallQuestions(BaseModel):
    """Validated JSON structure returned by Sarvam-105B for 3 recall questions."""

    model_config = ConfigDict(extra="ignore")

    questions: list[str] = Field(default_factory=list)


class LlmRecallFeedback(BaseModel):
    """Validated JSON structure returned by Sarvam-105B for 1-sentence recall feedback."""

    model_config = ConfigDict(extra="ignore")

    feedback: str = Field(min_length=1, max_length=400)
    correct: bool = True
    evidence_sentence_id: str | None = None


class LlmWordMeaning(BaseModel):
    """Validated JSON structure returned by Sarvam-105B for a contextual word meaning."""

    model_config = ConfigDict(extra="ignore")

    word: str | None = Field(default=None, max_length=120)
    meaning: str = Field(min_length=1, max_length=600)
