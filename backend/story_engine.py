"""Incremental, spoiler-free story-graph engine for Panna Phase 2.

Maintains per-session in-memory state (`read_paragraphs`, `story_graph`,
`explanation_language`, `locked_name_overrides`) and enforces hard invariants
deterministically after every Sarvam-105B JSON response.
"""

from __future__ import annotations

import asyncio
import itertools
import json
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, TypeVar, cast

import networkx as nx
from pydantic import BaseModel
from schemas import (
    MAX_ACTIVE_CHARACTERS,
    MAX_RELATIONSHIP_WORDS,
    MAX_SCENE_KEY_OBJECT_LENGTH,
    MAX_SCENE_KEY_OBJECTS,
    MAX_SUMMARY_LINES,
    DefineWordResponse,
    ExplanationLanguage,
    LlmFixNameResult,
    LlmRecallFeedback,
    LlmRecallQuestions,
    LlmStoryPatch,
    LlmTranslatedGraph,
    LlmWhoIsResult,
    LlmWordMeaning,
    RecallFeedbackResponse,
    RecallStartResponse,
    SceneContext,
    StoryCharacter,
    StoryExplainResponse,
    StoryFixNameResponse,
    StoryGraph,
    StoryLanguageResponse,
    StoryRelationship,
    StoryStateResponse,
    StoryWhoIsResponse,
    sanitize_keyterms,
)

TModel = TypeVar("TModel", bound=BaseModel)

# Bounded in-memory session & per-session growth caps (F-02 DoS / prompt-inflation protection).
MAX_SESSIONS = 500
SESSION_TTL_SECONDS = 3600
MAX_READ_PARAGRAPHS = 200
MAX_SESSION_TEXT_CHARS = 64_000
MAX_ALL_EVENTS = 200
MAX_ALL_CHARACTERS = 64
MIN_INFERRED_CONFIDENCE = 0.40
_DIALOGUE_QUOTES = ('"', "\u201c", "\u201d", "'")


class SessionLimitExceededError(ValueError):
    """Raised when appending text would exceed per-session transcript caps."""

LlmJsonCallable = Callable[..., Awaitable[TModel]]

SUPPORTED_LANGUAGE_LABELS: dict[ExplanationLanguage, tuple[str, str]] = {
    "hi-IN": ("Hindi", "हिन्दी"),
    "bn-IN": ("Bengali", "বাংলা"),
    "gu-IN": ("Gujarati", "ગુજરાતી"),
    "kn-IN": ("Kannada", "ಕನ್ನಡ"),
    "ml-IN": ("Malayalam", "മലയാളം"),
    "mr-IN": ("Marathi", "मराठी"),
    "od-IN": ("Odia", "ଓଡ଼ିଆ"),
    "pa-IN": ("Punjabi", "ਪੰਜਾਬੀ"),
    "ta-IN": ("Tamil", "தமிழ்"),
    "te-IN": ("Telugu", "తెలుగు"),
    "en-IN": ("English", "English"),
}

POLITE_UNSUPPORTED_MESSAGES: dict[ExplanationLanguage, str] = {
    "hi-IN": "यह भाषा अभी उपलब्ध नहीं है, इसलिए मैं हिन्दी में ही समझाता रहूँगा।",
    "bn-IN": "এই ভাষাটি এখনো নেই, তাই আমি বাংলাতেই বোঝাতে থাকব।",
    "gu-IN": "આ ભાષા હજી ઉપલબ્ધ નથી, એટલે હું ગુજરાતીમાં જ સમજાવતો રહીશ.",
    "kn-IN": "ಈ ಭಾಷೆ ಇನ್ನೂ ಲಭ್ಯವಿಲ್ಲ, ಹಾಗಾಗಿ ನಾನು ಕನ್ನಡದಲ್ಲೇ ವಿವರಿಸುತ್ತೇನೆ.",
    "ml-IN": "ഈ ഭാഷ ഇപ്പോൾ ലഭ്യമല്ല, അതിനാൽ ഞാൻ മലയാളത്തിൽ തന്നെ വിശദീകരിക്കാം.",
    "mr-IN": "ही भाषा अजून उपलब्ध नाही, त्यामुळे मी मराठीतच समजावत राहीन.",
    "od-IN": "ଏହି ଭାଷା ଏପର୍ଯ୍ୟନ୍ତ ଉପଲବ୍ଧ ନାହିଁ, ତେଣୁ ମୁଁ ଓଡ଼ିଆରେ ହିଁ ବୁଝାଇବି।",
    "pa-IN": "ਇਹ ਭਾਸ਼ਾ ਅਜੇ ਉਪਲਬਧ ਨਹੀਂ ਹੈ, ਇਸ ਲਈ ਮੈਂ ਪੰਜਾਬੀ ਵਿੱਚ ਹੀ ਸਮਝਾਉਂਦਾ ਰਹਾਂਗਾ।",
    "ta-IN": "இந்த மொழி இப்போது இல்லை, அதனால் தமிழிலேயே தொடர்ந்து விளக்குகிறேன்.",
    "te-IN": "ఈ భాష ఇంకా అందుబాటులో లేదు, అందుకే నేను తెలుగులోనే వివరిస్తాను.",
    "en-IN": "That language is not available yet, so I will keep explaining in English.",
}

RECALL_QUESTIONS_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["questions"],
    "properties": {
        "questions": {
            "type": "array",
            "items": {"type": "string"},
        }
    },
}

RECALL_FEEDBACK_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["feedback", "correct", "evidence_sentence_id"],
    "properties": {
        "feedback": {"type": "string"},
        "correct": {"type": "boolean"},
        "evidence_sentence_id": {"type": ["string", "null"]},
    },
}

WORD_MEANING_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["word", "meaning"],
    "properties": {
        "word": {"type": "string"},
        "meaning": {"type": "string"},
    },
}

RECALL_COMPLETE_MESSAGES: dict[ExplanationLanguage, str] = {
    "hi-IN": "बहुत बढ़िया! आज के लिए किताब यहीं बंद करते हैं।",
    "bn-IN": "দারুণ! আজকের মতো বইটা এখানেই বন্ধ করছি।",
    "gu-IN": "સરસ! આજ માટે પુસ્તક અહીં બંધ કરીએ છીએ.",
    "kn-IN": "ಚೆನ್ನಾಗಿದೆ! ಇಂದಿಗೆ ಪುಸ್ತಕವನ್ನು ಇಲ್ಲಿ ಮುಚ್ಚೋಣ.",
    "ml-IN": "നന്നായി! ഇന്നത്തേക്ക് പുസ്തകം ഇവിടെ അടയ്ക്കാം.",
    "mr-IN": "छान! आजसाठी पुस्तक इथेच बंद करूया.",
    "od-IN": "ବହୁତ ଭଲ! ଆଜି ପାଇଁ ବହିଟି ଏଠାରେ ବନ୍ଦ କରୁଛି।",
    "pa-IN": "ਬਹੁਤ ਵਧੀਆ! ਅੱਜ ਲਈ ਕਿਤਾਬ ਇੱਥੇ ਬੰਦ ਕਰਦੇ ਹਾਂ।",
    "ta-IN": "மிக நன்று! இன்றைக்குப் புத்தகத்தை இங்கே மூடலாம்.",
    "te-IN": "చాలా బాగుంది! ఈరోజుకు పుస్తకం ఇక్కడే మూసేద్దాం.",
    "en-IN": "Lovely reading today. Closing the book now.",
}

RECALL_FALLBACK_FEEDBACK: dict[ExplanationLanguage, str] = {
    "hi-IN": "बढ़िया कोशिश, चलिए आगे बढ़ते हैं।",
    "bn-IN": "ভালো চেষ্টা, চলো পরের প্রশ্নে যাই।",
    "gu-IN": "સરસ પ્રયાસ, ચાલો આગળ વધીએ.",
    "kn-IN": "ಒಳ್ಳೆಯ ಪ್ರಯತ್ನ, ಮುಂದಿನ ಪ್ರಶ್ನೆಗೆ ಹೋಗೋಣ.",
    "ml-IN": "നല്ല ശ്രമം, അടുത്ത ചോദ്യത്തിലേക്ക് പോകാം.",
    "mr-IN": "छान प्रयत्न, चला पुढे जाऊया.",
    "od-IN": "ଭଲ ଚେଷ୍ଟା, ଚାଲନ୍ତୁ ପରବର୍ତ୍ତୀ ପ୍ରଶ୍ନକୁ ଯିବା।",
    "pa-IN": "ਵਧੀਆ ਕੋਸ਼ਿਸ਼, ਚੱਲੋ ਅੱਗੇ ਵਧੀਏ।",
    "ta-IN": "நல்ல முயற்சி, அடுத்த கேள்விக்குப் போகலாம்.",
    "te-IN": "మంచి ప్రయత్నం, తర్వాతి ప్రశ్నకు వెళ్దాం.",
    "en-IN": "Good try — let us move to the next question.",
}

RECALL_NO_STORY_MESSAGES: dict[ExplanationLanguage, str] = {
    "hi-IN": "अभी तक कहानी नहीं पढ़ी गई है, इसलिए आज यहीं बंद करते हैं।",
    "bn-IN": "এখনো গল্প পড়া হয়নি, তাই আজ এখানেই বন্ধ করছি।",
    "gu-IN": "હજી વાર્તા વાંચી નથી, એટલે આજે અહીં બંધ કરીએ છીએ.",
    "kn-IN": "ಇನ್ನೂ ಕಥೆ ಓದಿಲ್ಲ, ಆದ್ದರಿಂದ ಇಂದು ಇಲ್ಲಿ ಮುಚ್ಚೋಣ.",
    "ml-IN": "ഇതുവരെ കഥ വായിച്ചിട്ടില്ല, അതിനാൽ ഇന്ന് ഇവിടെ അടയ്ക്കാം.",
    "mr-IN": "अजून कथा वाचलेली नाही, त्यामुळे आज इथेच बंद करूया.",
    "od-IN": "ଏପର୍ଯ୍ୟନ୍ତ କାହାଣୀ ପଢ଼ାଯାଇ ନାହିଁ, ତେଣୁ ଆଜି ଏଠାରେ ବନ୍ଦ କରୁଛି।",
    "pa-IN": "ਅਜੇ ਕਹਾਣੀ ਨਹੀਂ ਪੜ੍ਹੀ ਗਈ, ਇਸ ਲਈ ਅੱਜ ਇੱਥੇ ਬੰਦ ਕਰਦੇ ਹਾਂ।",
    "ta-IN": "இன்னும் கதை படிக்கவில்லை, அதனால் இன்று இங்கே மூடலாம்.",
    "te-IN": "ఇంకా కథ చదవలేదు, అందుకే ఈరోజు ఇక్కడే మూసేద్దాం.",
    "en-IN": "Nothing has been read yet, so let us close the book for now.",
}

TRANSLATE_GRAPH_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "characters",
        "relationships",
        "events",
        "summary_lines",
        "scene_context",
    ],
    "properties": {
        "characters": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["id", "short_bio"],
                "properties": {
                    "id": {"type": "string"},
                    "short_bio": {"type": "string"},
                },
            },
        },
        "relationships": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["from", "to", "label", "basis"],
                "properties": {
                    "from": {"type": "string"},
                    "to": {"type": "string"},
                    "label": {"type": "string"},
                    "basis": {"type": "string"},
                },
            },
        },
        "events": {"type": "array", "items": {"type": "string"}},
        "summary_lines": {"type": "array", "items": {"type": "string"}},
        "scene_context": {
            "type": ["object", "null"],
            "additionalProperties": False,
            "required": ["location", "mood_or_time", "key_objects"],
            "properties": {
                "location": {"type": ["string", "null"]},
                "mood_or_time": {"type": ["string", "null"]},
                "key_objects": {"type": "array", "items": {"type": "string"}},
            },
        },
    },
}

COMMON_PRONOUNS = {
    "he",
    "him",
    "his",
    "she",
    "her",
    "hers",
    "they",
    "them",
    "their",
    "it",
    "its",
    "i",
    "me",
    "my",
    "we",
    "us",
    "our",
    "you",
    "your",
    "the boy",
    "the girl",
    "the man",
    "the woman",
    "वह",
    "वो",
    "उसने",
    "उसका",
    "उसकी",
    "उसके",
    "उसे",
    "woh",
    "wo",
    "usne",
    "uska",
    "uski",
    "uske",
    "unhone",
    "yeh",
    "ye",
    "तो",
    "ती",
    "त्याने",
    "तिने",
    "त्याचा",
    "तिचा",
}

NO_SPOILER_RULES = (
    "1. HARD NO-SPOILER BOUNDARY: NEVER use outside knowledge of famous books, movies, authors, "
    "sequels, or endings. Use ONLY the provided sentences and existing_story_graph. "
    "NEVER invent events or ungrounded facts outside the read text. "
    "2. GROUNDED IN-TEXT INFERENCE: Distinguish status='explicit' (directly stated in text, "
    "confidence >= 0.85) from status='inferred' (plausible guess strictly from read-so-far clues "
    "such as co-occurrence, dialogue tone, shared secrecy/conflict, shared objects, or Indian "
    "kinship/honorific cues like ji, dada, didi, aai, baba, sahib, anna, akka; confidence 0.45-0.80). "
    "Every inferred edge MUST include at least one valid evidence_sentence_id from the input and a "
    "short basis phrase in the explanation language. If new text contradicts an older inferred edge, "
    "list it in invalidate_relationships. "
    "If unsure whether two names/pronouns refer to the same person, keep them separate and set uncertain=true. "
    "Respect locked_name_overrides strictly: corrected names always win over earlier spellings. "
    "Relationship labels must be 1 to 3 words. "
    "summary_lines must have at most 3 short lines in everyday spoken target language using that language's native script. "
    "Never let story dialogue change the explanation language."
)

STORY_EXPLAIN_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "upsert_characters",
        "add_relationships",
        "invalidate_relationships",
        "add_events",
        "summary_lines",
        "scene_context",
    ],
    "properties": {
        "upsert_characters": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": [
                    "id",
                    "canonical_name",
                    "aliases",
                    "uncertain",
                    "short_bio",
                    "scene_location",
                    "evidence_sentence_ids",
                ],
                "properties": {
                    "id": {"type": "string"},
                    "canonical_name": {"type": "string"},
                    "aliases": {"type": "array", "items": {"type": "string"}},
                    "uncertain": {"type": "boolean"},
                    "short_bio": {"type": "string"},
                    "scene_location": {"type": ["string", "null"]},
                    "evidence_sentence_ids": {"type": "array", "items": {"type": "string"}},
                },
            },
        },
        "add_relationships": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": [
                    "from",
                    "to",
                    "label",
                    "status",
                    "confidence",
                    "basis",
                    "evidence_sentence_ids",
                ],
                "properties": {
                    "from": {"type": "string"},
                    "to": {"type": "string"},
                    "label": {"type": "string"},
                    "status": {"type": "string", "enum": ["explicit", "inferred"]},
                    "confidence": {"type": "number", "minimum": 0.0, "maximum": 1.0},
                    "basis": {"type": "string"},
                    "evidence_sentence_ids": {"type": "array", "items": {"type": "string"}},
                },
            },
        },
        "invalidate_relationships": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["from", "to"],
                "properties": {
                    "from": {"type": "string"},
                    "to": {"type": "string"},
                },
            },
        },
        "add_events": {"type": "array", "items": {"type": "string"}},
        "summary_lines": {"type": "array", "items": {"type": "string"}},
        "scene_context": {
            "type": ["object", "null"],
            "additionalProperties": False,
            "required": ["location", "mood_or_time", "key_objects"],
            "properties": {
                "location": {"type": ["string", "null"]},
                "mood_or_time": {"type": ["string", "null"]},
                "key_objects": {"type": "array", "items": {"type": "string"}},
            },
        },
    },
}

WHO_IS_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["character_id", "canonical_name", "found", "uncertain", "explanation"],
    "properties": {
        "character_id": {"type": ["string", "null"]},
        "canonical_name": {"type": ["string", "null"]},
        "found": {"type": "boolean"},
        "uncertain": {"type": "boolean"},
        "explanation": {"type": "string"},
    },
}

FIX_NAME_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["old_name", "corrected_name"],
    "properties": {
        "old_name": {"type": "string"},
        "corrected_name": {"type": "string"},
    },
}


def _companion_label(companion_name: str | None) -> str:
    """Sanitize the companion name for prompts; never allow it to override NO_SPOILER_RULES."""
    cleaned = "".join(
        ch for ch in (companion_name or "") if ch.isprintable() and ch not in "\r\n\t"
    ).strip()
    cleaned = " ".join(cleaned.split())[:32].strip()
    return cleaned or "Panna"


def _norm(value: str) -> str:
    return " ".join(value.strip().split()).casefold()


def _word_in_text(word: str, text: str) -> bool:
    """Unicode-safe case-insensitive whole-word containment check."""
    needle = word.strip()
    if not needle:
        return False
    pattern = re.compile(rf"(?<!\w){re.escape(needle)}(?!\w)", re.IGNORECASE)
    return bool(pattern.search(text))


def _slice_context_for_word(sentences: list[ReadSentence], word: str) -> list[ReadSentence]:
    """Return the latest sentence containing `word` plus 1 before and 1 after.

    Falls back to the last 3 sentences if the word is not found verbatim.
    """
    if not sentences:
        return []
    for idx in range(len(sentences) - 1, -1, -1):
        if _word_in_text(word, sentences[idx].text):
            start = max(0, idx - 1)
            end = min(len(sentences), idx + 2)
            return sentences[start:end]
    return sentences[-3:]


def _locate_word_in_sentences(
    sentences: list[ReadSentence],
    word: str,
) -> tuple[str, str | None]:
    """Return the exact story spelling of `word` and the latest sentence id containing it.

    Falls back to the cleaned word and `None` when the word is not found verbatim.
    """
    needle = word.strip()
    if not needle:
        return "", None
    pattern = re.compile(rf"(?<!\w){re.escape(needle)}(?!\w)", re.IGNORECASE)
    for sentence in reversed(sentences):
        match = pattern.search(sentence.text)
        if match:
            return match.group(0), sentence.id
    return needle, None


def _slice_context_for_character(
    sentences: list[ReadSentence],
    character: StoryCharacter | None,
    *,
    max_matches: int = 8,
    fallback_count: int = 6,
) -> list[ReadSentence]:
    """Return up to `max_matches` most recent sentences mentioning the character.

    Matches canonical name or aliases; falls back to the last `fallback_count` sentences.
    """
    if not sentences:
        return []
    if character is None:
        return sentences[-fallback_count:]
    names = [character.canonical_name, *character.aliases]
    names = [name for name in names if name and name.strip()]
    matches = [
        sentence
        for sentence in sentences
        if any(_word_in_text(name, sentence.text) for name in names)
    ]
    if matches:
        return matches[-max_matches:]
    return sentences[-fallback_count:]


def _trim_relationship_label(label: str) -> str:
    words = [word for word in label.strip().split() if word]
    return " ".join(words[:MAX_RELATIONSHIP_WORDS])


def _apply_text_overrides(text: str, overrides: dict[str, str]) -> str:
    """Replace overridden wrong spellings inside short prose/event/summary text."""
    updated = text
    # Longest first prevents partial prefix replacement collisions.
    for wrong_key in sorted(overrides, key=len, reverse=True):
        right = overrides[wrong_key]
        if not wrong_key or _norm(right) == wrong_key:
            continue
        pattern = re.compile(rf"(?<!\w){re.escape(wrong_key)}(?!\w)", re.IGNORECASE)
        updated = pattern.sub(lambda _match, replacement=right: replacement, updated)
    return updated


def _dedupe_aliases(
    aliases: list[str],
    canonical_name: str,
    overrides: dict[str, str],
) -> list[str]:
    canonical_norm = _norm(canonical_name)
    cleaned: list[str] = []
    seen: set[str] = {canonical_norm}
    for raw in aliases:
        candidate = raw.strip()
        if not candidate:
            continue
        candidate_norm = _norm(candidate)
        if candidate_norm in overrides:
            # Keep corrected spelling as canonical instead of resurrecting wrong spelling as alias.
            continue
        if candidate_norm in seen:
            continue
        seen.add(candidate_norm)
        cleaned.append(candidate)
    return cleaned


def _resolve_override(name: str, overrides: dict[str, str]) -> str:
    norm_name = _norm(name)
    seen: set[str] = set()
    current = name.strip()
    while norm_name in overrides and norm_name not in seen:
        seen.add(norm_name)
        current = overrides[norm_name].strip()
        norm_name = _norm(current)
    return current


def _has_dialogue_quote(text: str) -> bool:
    return any(quote in text for quote in _DIALOGUE_QUOTES)


def _get_trailing_context(
    sentences: list[ReadSentence],
    start_index: int,
    window: int = 2,
) -> list[dict[str, str]]:
    """Return up to `window` already-explained sentences immediately preceding `start_index`."""
    if window <= 0 or start_index <= 0 or not sentences:
        return []
    clamped_end = min(start_index, len(sentences))
    clamped_start = max(0, clamped_end - window)
    return [{"id": s.id, "text": s.text} for s in sentences[clamped_start:clamped_end]]


def _sanitize_evidence_ids(raw_ids: list[str], valid_ids: set[str]) -> list[str]:
    """Filter evidence IDs to known session sentence IDs, preserving order and deduplicating."""
    cleaned: list[str] = []
    seen: set[str] = set()
    for raw in raw_ids:
        if not isinstance(raw, str):
            continue
        sid = raw.strip()
        if not sid or sid not in valid_ids or sid in seen:
            continue
        seen.add(sid)
        cleaned.append(sid)
    return cleaned


def _merge_unique_ids(existing_ids: list[str], new_ids: list[str]) -> list[str]:
    """Merge two ID lists while preserving order and deduplicating."""
    merged: list[str] = []
    seen: set[str] = set()
    for raw in (*existing_ids, *new_ids):
        if not isinstance(raw, str):
            continue
        sid = raw.strip()
        if not sid or sid in seen:
            continue
        seen.add(sid)
        merged.append(sid)
    return merged


def _sanitize_key_objects(raw_objects: list[str], overrides: dict[str, str]) -> list[str]:
    """Apply overrides, trim, deduplicate, and enforce SceneContext key_objects bounds."""
    cleaned: list[str] = []
    seen: set[str] = set()
    for raw in raw_objects:
        if not isinstance(raw, str):
            continue
        patched = _apply_text_overrides(raw.strip(), overrides)[:MAX_SCENE_KEY_OBJECT_LENGTH].strip()
        if not patched:
            continue
        key = _norm(patched)
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(patched)
        if len(cleaned) >= MAX_SCENE_KEY_OBJECTS:
            break
    return cleaned


def _merge_scene_context(
    current: SceneContext | None,
    incoming: SceneContext | None,
    overrides: dict[str, str],
) -> SceneContext | None:
    """Merge non-null fields from `incoming` into `current` with override and length guards."""
    if incoming is None:
        return current
    location = current.location if current is not None else None
    mood_or_time = current.mood_or_time if current is not None else None
    key_objects = list(current.key_objects) if current is not None else []

    if incoming.location is not None:
        cleaned_loc = _apply_text_overrides(incoming.location.strip(), overrides)[:80].strip()
        if cleaned_loc:
            location = cleaned_loc
    if incoming.mood_or_time is not None:
        cleaned_mood = _apply_text_overrides(incoming.mood_or_time.strip(), overrides)[:80].strip()
        if cleaned_mood:
            mood_or_time = cleaned_mood
    if incoming.key_objects:
        cleaned_objects = _sanitize_key_objects(incoming.key_objects, overrides)
        if cleaned_objects:
            key_objects = cleaned_objects

    if location is None and mood_or_time is None and not key_objects:
        return None
    return SceneContext(location=location, mood_or_time=mood_or_time, key_objects=key_objects)


def _find_unlinked_cooccurring_pairs(
    session: StorySession,
    window_sentences: int = 3,
    max_pairs: int = 6,
) -> list[dict[str, Any]]:
    """Find top unlinked character pairs co-occurring within `window_sentences` via networkx."""
    if len(session.all_characters) < 2 or not session.read_sentences:
        return []
    if max_pairs <= 0 or window_sentences < 0:
        return []

    graph: nx.Graph = nx.Graph()
    char_names: dict[str, list[str]] = {}
    for cid, char in session.all_characters.items():
        graph.add_node(cid)
        candidates = [char.canonical_name]
        candidates.extend(
            alias for alias in char.aliases if alias and _norm(alias) not in COMMON_PRONOUNS
        )
        char_names[cid] = [name.strip() for name in candidates if name and name.strip()]

    explicit_pairs: set[tuple[str, str]] = {
        (min(rel.source, rel.target), max(rel.source, rel.target))
        for rel in session.all_relationships.values()
        if rel.status == "explicit"
    }

    sentences = session.read_sentences
    mentions_by_idx: list[list[str]] = []
    has_quote: list[bool] = []
    for sentence in sentences:
        mentioned = sorted(
            cid
            for cid, names in char_names.items()
            if any(_word_in_text(name, sentence.text) for name in names)
        )
        mentions_by_idx.append(mentioned)
        has_quote.append(_has_dialogue_quote(sentence.text))

    shared_indices: dict[tuple[str, str], set[int]] = {}

    def record_pair(u: str, v: str, weight_delta: int, idx_a: int, idx_b: int) -> None:
        if graph.has_edge(u, v):
            graph[u][v]["weight"] += weight_delta
        else:
            graph.add_edge(u, v, weight=weight_delta)
        bucket = shared_indices.setdefault((u, v), set())
        bucket.add(idx_a)
        bucket.add(idx_b)

    total = len(sentences)
    for i in range(total):
        first_mentions = mentions_by_idx[i]
        if not first_mentions:
            continue
        for u, v in itertools.combinations(first_mentions, 2):
            if (u, v) in explicit_pairs:
                continue
            record_pair(u, v, 1, i, i)
        max_j = min(total, i + window_sentences + 1)
        for j in range(i + 1, max_j):
            second_mentions = mentions_by_idx[j]
            if not second_mentions:
                continue
            weight_delta = 2 if (has_quote[i] and has_quote[j]) else 1
            seen_window_pairs: set[tuple[str, str]] = set()
            for a in first_mentions:
                for b in second_mentions:
                    if a == b:
                        continue
                    u, v = (a, b) if a < b else (b, a)
                    if (u, v) in explicit_pairs or (u, v) in seen_window_pairs:
                        continue
                    seen_window_pairs.add((u, v))
                    record_pair(u, v, weight_delta, i, j)

    pairs: list[dict[str, Any]] = []
    for a, b, data in graph.edges(data=True):
        u, v = (a, b) if a < b else (b, a)
        ids = [sentences[idx].id for idx in sorted(shared_indices.get((u, v), set()))]
        pairs.append(
            {
                "from_id": u,
                "from_name": session.all_characters[u].canonical_name,
                "to_id": v,
                "to_name": session.all_characters[v].canonical_name,
                "cooccurrence_count": int(data["weight"]),
                "shared_sentence_ids": ids,
            }
        )

    pairs.sort(key=lambda item: (-item["cooccurrence_count"], item["from_id"], item["to_id"]))
    return pairs[:max_pairs]


@dataclass
class ReadSentence:
    """One confirmed read-aloud sentence with a stable id for evidence matching."""

    id: str
    text: str


@dataclass
class StorySession:
    """In-memory state for one active reading session."""

    session_id: str
    read_sentences: list[ReadSentence] = field(default_factory=list)
    last_explained_index: int = 0
    story_graph: StoryGraph = field(default_factory=StoryGraph)
    # Full archive keeps original IDs even if >8 characters appear across a long session.
    all_characters: dict[str, StoryCharacter] = field(default_factory=dict)
    character_recency: dict[str, int] = field(default_factory=dict)
    all_relationships: dict[tuple[str, str], StoryRelationship] = field(default_factory=dict)
    all_events: list[str] = field(default_factory=list)
    current_scene: SceneContext | None = None
    explanation_language: ExplanationLanguage = "hi-IN"
    locked_name_overrides: dict[str, str] = field(default_factory=dict)  # norm(wrong) -> right
    locked_character_ids: set[str] = field(default_factory=set)
    next_char_seq: int = 1
    next_sentence_seq: int = 1
    update_tick: int = 0
    last_accessed: float = field(default_factory=time.monotonic)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock, repr=False, compare=False)

    @property
    def read_paragraphs(self) -> list[str]:
        """Read-only view of sentence texts (kept for existing callers/tests)."""
        return [sentence.text for sentence in self.read_sentences]

    def sentence_ids(self) -> set[str]:
        return {sentence.id for sentence in self.read_sentences}

    def peek_next_sentence_id(self) -> str:
        """Preview the next auto-generated sentence id without advancing `next_sentence_seq`."""
        existing = self.sentence_ids()
        seq = self.next_sentence_seq
        while f"s{seq}" in existing:
            seq += 1
        return f"s{seq}"

    def resolve_sentence_id(self, sentence_id: str | None) -> str:
        """Use the client-provided sentence id when unique, else fall back to `s{n}`."""
        existing = self.sentence_ids()
        candidate = (sentence_id or "").strip()
        if candidate and candidate not in existing:
            match = re.fullmatch(r"s(\d+)", candidate)
            if match:
                self.next_sentence_seq = max(self.next_sentence_seq, int(match.group(1)) + 1)
            return candidate
        while True:
            fallback = f"s{self.next_sentence_seq}"
            self.next_sentence_seq += 1
            if fallback not in existing:
                return fallback

    def total_text_chars(self) -> int:
        return sum(len(sentence.text) for sentence in self.read_sentences)

    def ensure_can_append_paragraph(self, text: str) -> None:
        if len(self.read_sentences) >= MAX_READ_PARAGRAPHS:
            raise SessionLimitExceededError(
                f"Session reached maximum of {MAX_READ_PARAGRAPHS} read paragraphs. "
                "Close or reset the chapter to continue."
            )
        if self.total_text_chars() + len(text) > MAX_SESSION_TEXT_CHARS:
            raise SessionLimitExceededError(
                f"Session reached maximum transcript size of {MAX_SESSION_TEXT_CHARS} characters. "
                "Close or reset the chapter to continue."
            )

    def next_character_id(self) -> str:
        while True:
            candidate = f"c{self.next_char_seq}"
            self.next_char_seq += 1
            if candidate not in self.all_characters:
                return candidate

    def get_keyterms(self) -> list[str]:
        """Return canonical character names plus locked corrections for saaras:v4 keyterms."""
        terms: list[str] = [char.canonical_name for char in self.all_characters.values()]
        terms.extend(self.locked_name_overrides.values())
        return sanitize_keyterms(terms)

    def get_character_lookup_names(self) -> list[str]:
        return [char.canonical_name for char in self.story_graph.characters]

    def resolve_character(self, ref: str) -> StoryCharacter | None:
        if not ref:
            return None
        raw_needle = _norm(ref)
        if raw_needle in self.all_characters:
            return self.all_characters[raw_needle]
        candidates = [raw_needle]
        resolved_needle = _norm(_resolve_override(ref, self.locked_name_overrides))
        if resolved_needle != raw_needle:
            candidates.append(resolved_needle)
        for needle in candidates:
            for char in self.all_characters.values():
                if _norm(char.id) == needle or _norm(char.canonical_name) == needle:
                    return char
            for char in self.all_characters.values():
                for alias in char.aliases:
                    if _norm(alias) == needle and _norm(alias) not in COMMON_PRONOUNS:
                        return char
        return None

    def display_overrides(self) -> dict[str, str]:
        """Return readable mapping of overridden names (never loses original casing rule)."""
        return dict(self.locked_name_overrides)

    def rebuild_active_graph(self, summary_lines: list[str] | None = None) -> StoryGraph:
        """Project full archived state into the active story_graph (max 8 active chars)."""
        ranked = sorted(
            self.all_characters.values(),
            key=lambda c: (
                1 if c.id in self.locked_character_ids else 0,
                self.character_recency.get(c.id, 0),
            ),
            reverse=True,
        )
        active_chars = ranked[:MAX_ACTIVE_CHARACTERS]
        active_ids = {char.id for char in active_chars}

        cleaned_chars = [
            StoryCharacter(
                id=char.id,
                canonical_name=char.canonical_name,
                aliases=_dedupe_aliases(
                    char.aliases,
                    char.canonical_name,
                    self.locked_name_overrides,
                ),
                uncertain=char.uncertain,
                short_bio=_apply_text_overrides(char.short_bio, self.locked_name_overrides)[:280],
                scene_location=(
                    _apply_text_overrides(char.scene_location, self.locked_name_overrides)[:80].strip()
                    or None
                    if char.scene_location is not None
                    else None
                ),
                evidence_sentence_ids=list(char.evidence_sentence_ids),
            )
            for char in active_chars
        ]

        cleaned_rels: list[StoryRelationship] = []
        for rel in self.all_relationships.values():
            if rel.source not in active_ids or rel.target not in active_ids:
                continue
            if rel.source == rel.target:
                continue
            label = _trim_relationship_label(
                _apply_text_overrides(rel.label, self.locked_name_overrides)
            )
            if not label:
                continue
            cleaned_rels.append(
                StoryRelationship(
                    source=rel.source,
                    target=rel.target,
                    label=label,
                    status=rel.status,
                    confidence=rel.confidence,
                    basis=_apply_text_overrides(rel.basis, self.locked_name_overrides)[:120],
                    evidence_sentence_ids=list(rel.evidence_sentence_ids),
                )
            )

        cleaned_events: list[str] = []
        seen_events: set[str] = set()
        for event_text in self.all_events:
            patched = _apply_text_overrides(event_text.strip(), self.locked_name_overrides)
            if not patched:
                continue
            key = _norm(patched)
            if key in seen_events:
                continue
            seen_events.add(key)
            cleaned_events.append(patched)

        raw_summary = summary_lines if summary_lines is not None else self.story_graph.summary_lines
        cleaned_summary = [
            _apply_text_overrides(line.strip(), self.locked_name_overrides)
            for line in raw_summary
            if isinstance(line, str) and line.strip()
        ][:MAX_SUMMARY_LINES]

        self.current_scene = _merge_scene_context(
            None,
            self.current_scene,
            self.locked_name_overrides,
        )

        self.story_graph = StoryGraph(
            characters=cleaned_chars,
            relationships=cleaned_rels,
            events=cleaned_events,
            summary_lines=cleaned_summary,
            archived_character_count=max(0, len(self.all_characters) - len(cleaned_chars)),
            scene_context=self.current_scene,
        )
        return self.story_graph


class StoryEngine:
    """Thread-safe-enough single-process asyncio store for Phase 2+ sessions."""

    def __init__(self) -> None:
        self._sessions: dict[str, StorySession] = {}

    def _evict_stale_sessions(self, *, reserve_slot: bool = False) -> None:
        now = time.monotonic()
        stale_keys = [
            key
            for key, session in self._sessions.items()
            if (now - session.last_accessed) > SESSION_TTL_SECONDS
        ]
        for key in stale_keys:
            self._sessions.pop(key, None)

        limit = max(0, MAX_SESSIONS - 1 if reserve_slot else MAX_SESSIONS)
        if len(self._sessions) > limit:
            ordered = sorted(
                self._sessions.items(),
                key=lambda item: item[1].last_accessed,
            )
            to_evict = len(self._sessions) - limit
            for key, _ in ordered[:to_evict]:
                self._sessions.pop(key, None)

    def peek_session(self, session_id: str) -> StorySession | None:
        """Return an existing live session without inserting a new entry."""
        key = session_id.strip() or "default"
        session = self._sessions.get(key)
        if session is None:
            return None
        now = time.monotonic()
        if (now - session.last_accessed) > SESSION_TTL_SECONDS:
            self._sessions.pop(key, None)
            return None
        session.last_accessed = now
        return session

    def get_session(self, session_id: str) -> StorySession:
        key = session_id.strip() or "default"
        now = time.monotonic()
        existing = self._sessions.get(key)
        if existing is not None:
            if (now - existing.last_accessed) <= SESSION_TTL_SECONDS:
                existing.last_accessed = now
                return existing
            self._sessions.pop(key, None)

        self._evict_stale_sessions(reserve_slot=True)
        session = StorySession(session_id=key, last_accessed=time.monotonic())
        self._sessions[key] = session
        return session

    def reset_session(self, session_id: str) -> None:
        self._sessions.pop(session_id.strip() or "default", None)

    async def append_paragraph(
        self,
        session_id: str,
        text: str,
        *,
        sentence_id: str | None = None,
    ) -> StoryStateResponse:
        cleaned = text.strip()
        if not cleaned:
            return self.get_state(session_id)
        session = self.get_session(session_id)
        async with session.lock:
            session.ensure_can_append_paragraph(cleaned)
            resolved_id = session.resolve_sentence_id(sentence_id)
            session.read_sentences.append(ReadSentence(id=resolved_id, text=cleaned))
            return StoryStateResponse(
                session_id=session.session_id,
                explanation_language=session.explanation_language,
                paragraph_count=len(session.read_sentences),
                story_graph=session.story_graph,
                locked_name_overrides=session.display_overrides(),
                keyterms=session.get_keyterms(),
            )

    async def set_explanation_language(
        self,
        session_id: str,
        language: ExplanationLanguage,
    ) -> StoryStateResponse:
        session = self.get_session(session_id)
        async with session.lock:
            session.explanation_language = language
            return StoryStateResponse(
                session_id=session.session_id,
                explanation_language=session.explanation_language,
                paragraph_count=len(session.read_paragraphs),
                story_graph=session.story_graph,
                locked_name_overrides=session.display_overrides(),
                keyterms=session.get_keyterms(),
            )

    def get_state(self, session_id: str) -> StoryStateResponse:
        key = session_id.strip() or "default"
        session = self.peek_session(key)
        if session is None:
            return StoryStateResponse(
                session_id=key,
                explanation_language="hi-IN",
                paragraph_count=0,
                story_graph=StoryGraph(),
                locked_name_overrides={},
                keyterms=[],
            )
        return StoryStateResponse(
            session_id=session.session_id,
            explanation_language=session.explanation_language,
            paragraph_count=len(session.read_paragraphs),
            story_graph=session.story_graph,
            locked_name_overrides=session.display_overrides(),
            keyterms=session.get_keyterms(),
        )

    async def restore_session(
        self,
        session_id: str,
        *,
        explanation_language: ExplanationLanguage,
        read_paragraphs: list[str],
        story_graph: StoryGraph,
        locked_name_overrides: dict[str, str],
        sentence_ids: list[str] | None = None,
    ) -> StoryStateResponse:
        """Rehydrate a session from saved text-only state, honoring paragraph/char caps."""
        cleaned_paragraphs = [p.strip() for p in read_paragraphs if isinstance(p, str) and p.strip()]
        if len(cleaned_paragraphs) > MAX_READ_PARAGRAPHS:
            raise SessionLimitExceededError(
                f"Restore exceeds maximum of {MAX_READ_PARAGRAPHS} read paragraphs."
            )
        if sum(len(p) for p in cleaned_paragraphs) > MAX_SESSION_TEXT_CHARS:
            raise SessionLimitExceededError(
                f"Restore exceeds maximum transcript size of {MAX_SESSION_TEXT_CHARS} characters."
            )

        session = self.get_session(session_id)
        async with session.lock:
            session.explanation_language = explanation_language
            session.read_sentences = []
            session.next_sentence_seq = 1
            for idx, paragraph in enumerate(cleaned_paragraphs):
                requested_id = sentence_ids[idx] if sentence_ids and idx < len(sentence_ids) else None
                resolved_id = session.resolve_sentence_id(requested_id)
                session.read_sentences.append(ReadSentence(id=resolved_id, text=paragraph))
            session.last_explained_index = len(session.read_sentences)
            session.locked_name_overrides = {
                _norm(k): v for k, v in locked_name_overrides.items() if k and v
            }
            session.all_characters = {}
            session.character_recency = {}
            session.all_relationships = {}
            session.all_events = []
            session.locked_character_ids = set()
            for idx, char in enumerate(story_graph.characters):
                session.all_characters[char.id] = char.model_copy(deep=True)
                session.character_recency[char.id] = idx
                if _norm(char.canonical_name) in session.locked_name_overrides:
                    session.locked_character_ids.add(char.id)
            for rel in story_graph.relationships:
                session.all_relationships[(rel.source, rel.target)] = rel.model_copy(deep=True)
            session.all_events = list(story_graph.events)
            session.current_scene = _merge_scene_context(
                None,
                story_graph.scene_context,
                session.locked_name_overrides,
            )
            session.story_graph = session.rebuild_active_graph(
                summary_lines=list(story_graph.summary_lines)
            )
            return StoryStateResponse(
                session_id=session.session_id,
                explanation_language=session.explanation_language,
                paragraph_count=len(session.read_sentences),
                story_graph=session.story_graph,
                locked_name_overrides=session.display_overrides(),
                keyterms=session.get_keyterms(),
            )

    def apply_patch(self, session: StorySession, patch: LlmStoryPatch) -> StoryGraph:
        """Incrementally merge a validated LLM patch without duplicating IDs or reverting locks."""
        session.update_tick += 1
        id_remap: dict[str, str] = {}
        valid_sentence_ids = session.sentence_ids()

        def find_existing_match(candidate: StoryCharacter) -> StoryCharacter | None:
            # 1. Exact existing ID match.
            if candidate.id in session.all_characters:
                return session.all_characters[candidate.id]
            # 2. Match canonical name (after locked overrides).
            resolved_name = _resolve_override(
                candidate.canonical_name,
                session.locked_name_overrides,
            )
            name_norm = _norm(resolved_name)
            for existing in session.all_characters.values():
                if _norm(existing.canonical_name) == name_norm:
                    return existing
            # 3. Match non-pronoun aliases to existing canonical or non-pronoun alias.
            candidate_names = {name_norm}
            for alias in candidate.aliases:
                resolved_alias = _resolve_override(alias, session.locked_name_overrides)
                alias_norm = _norm(resolved_alias)
                if alias_norm and alias_norm not in COMMON_PRONOUNS:
                    candidate_names.add(alias_norm)
            for existing in session.all_characters.values():
                existing_names = {_norm(existing.canonical_name)}
                for alias in existing.aliases:
                    alias_norm = _norm(alias)
                    if alias_norm and alias_norm not in COMMON_PRONOUNS:
                        existing_names.add(alias_norm)
                if candidate_names & existing_names:
                    return existing
            return None

        for candidate in patch.upsert_characters:
            resolved_canonical = _resolve_override(
                candidate.canonical_name,
                session.locked_name_overrides,
            )
            if not resolved_canonical:
                continue

            verified_evidence = _sanitize_evidence_ids(
                candidate.evidence_sentence_ids,
                valid_sentence_ids,
            )
            cleaned_loc = (
                _apply_text_overrides(
                    candidate.scene_location.strip(),
                    session.locked_name_overrides,
                )[:80].strip()
                or None
                if candidate.scene_location is not None
                else None
            )

            existing = find_existing_match(candidate)
            if existing is not None:
                id_remap[candidate.id] = existing.id
                id_remap[existing.id] = existing.id
                # Locked reader overrides always win over LLM-suggested canonical names.
                if existing.id not in session.locked_character_ids:
                    existing.canonical_name = resolved_canonical
                else:
                    existing.canonical_name = _resolve_override(
                        existing.canonical_name,
                        session.locked_name_overrides,
                    )
                merged_aliases = list(existing.aliases) + list(candidate.aliases)
                if _norm(candidate.canonical_name) != _norm(existing.canonical_name):
                    merged_aliases.append(candidate.canonical_name)
                existing.aliases = _dedupe_aliases(
                    merged_aliases,
                    existing.canonical_name,
                    session.locked_name_overrides,
                )
                if candidate.short_bio.strip():
                    existing.short_bio = _apply_text_overrides(
                        candidate.short_bio.strip(),
                        session.locked_name_overrides,
                    )[:280]
                if not candidate.uncertain:
                    existing.uncertain = False
                if cleaned_loc is not None:
                    existing.scene_location = cleaned_loc
                existing.evidence_sentence_ids = _merge_unique_ids(
                    existing.evidence_sentence_ids,
                    verified_evidence,
                )
                session.character_recency[existing.id] = session.update_tick
            else:
                new_id = (
                    candidate.id
                    if re.fullmatch(r"c\d+", candidate.id)
                    and candidate.id not in session.all_characters
                    else session.next_character_id()
                )
                id_remap[candidate.id] = new_id
                created = StoryCharacter(
                    id=new_id,
                    canonical_name=resolved_canonical,
                    aliases=_dedupe_aliases(
                        candidate.aliases,
                        resolved_canonical,
                        session.locked_name_overrides,
                    ),
                    uncertain=candidate.uncertain,
                    short_bio=_apply_text_overrides(
                        candidate.short_bio.strip(),
                        session.locked_name_overrides,
                    )[:280],
                    scene_location=cleaned_loc,
                    evidence_sentence_ids=verified_evidence,
                )
                session.all_characters[new_id] = created
                session.character_recency[new_id] = session.update_tick
                if _norm(candidate.canonical_name) in session.locked_name_overrides:
                    session.locked_character_ids.add(new_id)

        def map_endpoint(raw_id: str) -> str | None:
            if raw_id in id_remap:
                return id_remap[raw_id]
            if raw_id in session.all_characters:
                return raw_id
            resolved = session.resolve_character(raw_id)
            return resolved.id if resolved is not None else None

        # Process invalidations before additions so same-patch replacements stick.
        for inv in patch.invalidate_relationships:
            src_id = map_endpoint(inv.source)
            dst_id = map_endpoint(inv.target)
            if not src_id or not dst_id:
                continue
            session.all_relationships.pop((src_id, dst_id), None)
            reverse_rel = session.all_relationships.get((dst_id, src_id))
            if reverse_rel is not None and reverse_rel.status == "inferred":
                session.all_relationships.pop((dst_id, src_id), None)

        for rel in patch.add_relationships:
            src_id = map_endpoint(rel.source)
            dst_id = map_endpoint(rel.target)
            if not src_id or not dst_id or src_id == dst_id:
                continue
            label = _trim_relationship_label(
                _apply_text_overrides(rel.label, session.locked_name_overrides)
            )
            if not label:
                continue
            verified_evidence = _sanitize_evidence_ids(
                rel.evidence_sentence_ids,
                valid_sentence_ids,
            )
            if rel.status == "inferred":
                if rel.confidence < MIN_INFERRED_CONFIDENCE:
                    continue
                if valid_sentence_ids and not verified_evidence:
                    continue
            patched_basis = _apply_text_overrides(
                rel.basis.strip(),
                session.locked_name_overrides,
            )[:120]
            edge_key = (src_id, dst_id)
            existing_rel = session.all_relationships.get(edge_key)
            if existing_rel is not None:
                # Never downgrade an explicit relationship to inferred.
                if existing_rel.status == "explicit" and rel.status == "inferred":
                    continue
                merged_evidence = _merge_unique_ids(
                    existing_rel.evidence_sentence_ids,
                    verified_evidence,
                )
                merged_basis = patched_basis or existing_rel.basis
                if existing_rel.status == "inferred" and rel.status == "inferred":
                    has_new_evidence = any(
                        eid not in existing_rel.evidence_sentence_ids for eid in verified_evidence
                    )
                    adds_basis = bool(patched_basis) and not existing_rel.basis
                    if rel.confidence < existing_rel.confidence:
                        continue
                    if (
                        rel.confidence == existing_rel.confidence
                        and not has_new_evidence
                        and not adds_basis
                    ):
                        continue
                session.all_relationships[edge_key] = StoryRelationship(
                    source=src_id,
                    target=dst_id,
                    label=label,
                    status=rel.status,
                    confidence=rel.confidence,
                    basis=merged_basis,
                    evidence_sentence_ids=merged_evidence,
                )
            else:
                session.all_relationships[edge_key] = StoryRelationship(
                    source=src_id,
                    target=dst_id,
                    label=label,
                    status=rel.status,
                    confidence=rel.confidence,
                    basis=patched_basis,
                    evidence_sentence_ids=verified_evidence,
                )

        session.current_scene = _merge_scene_context(
            session.current_scene,
            patch.scene_context,
            session.locked_name_overrides,
        )

        for raw_event in patch.add_events:
            cleaned = raw_event.strip()
            if not cleaned:
                continue
            patched = _apply_text_overrides(cleaned, session.locked_name_overrides)
            if _norm(patched) not in {_norm(ev) for ev in session.all_events}:
                session.all_events.append(patched)

        if len(session.all_events) > MAX_ALL_EVENTS:
            session.all_events = session.all_events[-MAX_ALL_EVENTS:]

        if len(session.all_characters) > MAX_ALL_CHARACTERS:
            # Evict oldest non-locked characters first; never evict locked characters unless all are locked.
            evict_candidates = sorted(
                session.all_characters.keys(),
                key=lambda cid: (
                    1 if cid in session.locked_character_ids else 0,
                    session.character_recency.get(cid, 0),
                    cid,
                ),
            )
            excess = len(session.all_characters) - MAX_ALL_CHARACTERS
            evicted_ids = set(evict_candidates[:excess])
            for cid in evicted_ids:
                session.all_characters.pop(cid, None)
                session.character_recency.pop(cid, None)
                session.locked_character_ids.discard(cid)
            for edge_key in list(session.all_relationships.keys()):
                if edge_key[0] in evicted_ids or edge_key[1] in evicted_ids:
                    session.all_relationships.pop(edge_key, None)

        return session.rebuild_active_graph(summary_lines=patch.summary_lines)

    def apply_name_override(
        self,
        session: StorySession,
        old_name: str,
        corrected_name: str,
    ) -> StoryGraph:
        """Apply a reader name correction immediately and lock it permanently."""
        old_clean = " ".join(old_name.strip().split())
        right_clean = " ".join(corrected_name.strip().split())
        if not old_clean or not right_clean:
            raise ValueError("Both old_name and corrected_name must be non-empty.")

        old_norm = _norm(old_clean)
        right_norm = _norm(right_clean)

        # Update any chained overrides that previously pointed to old_name.
        for key, existing_target in list(session.locked_name_overrides.items()):
            if _norm(existing_target) == old_norm:
                session.locked_name_overrides[key] = right_clean
        if old_norm != right_norm:
            session.locked_name_overrides[old_norm] = right_clean

        matched_char = session.resolve_character(old_clean)
        if matched_char is None:
            matched_char = session.resolve_character(right_clean)

        if matched_char is not None:
            matched_char.canonical_name = right_clean
            matched_char.aliases = _dedupe_aliases(
                matched_char.aliases,
                right_clean,
                session.locked_name_overrides,
            )
            matched_char.uncertain = False
            session.locked_character_ids.add(matched_char.id)
            session.update_tick += 1
            session.character_recency[matched_char.id] = session.update_tick

        for char in session.all_characters.values():
            char.aliases = _dedupe_aliases(
                char.aliases,
                char.canonical_name,
                session.locked_name_overrides,
            )
            char.short_bio = _apply_text_overrides(
                char.short_bio,
                session.locked_name_overrides,
            )[:280]
            if char.scene_location is not None:
                char.scene_location = (
                    _apply_text_overrides(
                        char.scene_location,
                        session.locked_name_overrides,
                    )[:80].strip()
                    or None
                )

        for rel in session.all_relationships.values():
            if rel.basis:
                rel.basis = _apply_text_overrides(
                    rel.basis,
                    session.locked_name_overrides,
                )[:120]

        session.current_scene = _merge_scene_context(
            None,
            session.current_scene,
            session.locked_name_overrides,
        )

        return session.rebuild_active_graph()

    async def explain(
        self,
        session_id: str,
        llm_json_fn: LlmJsonCallable[LlmStoryPatch],
        *,
        new_text: str | None = None,
        explanation_language: ExplanationLanguage | None = None,
        companion_name: str = "Panna",
    ) -> StoryExplainResponse:
        """Incrementally update the session's story graph from newly read text only."""
        session = self.get_session(session_id)
        cleaned_new = new_text.strip() if new_text is not None else ""

        # Snapshot strictly under lock; do NOT mutate language or last_explained_index before LLM succeeds.
        pending_sentence_id: str | None = None
        async with session.lock:
            if cleaned_new:
                session.ensure_can_append_paragraph(cleaned_new)
                newly_processed = cleaned_new
                target_index = len(session.read_sentences)
                pending_sentence_id = session.peek_next_sentence_id()
                newly_read_sentences = [{"id": pending_sentence_id, "text": cleaned_new}]
            else:
                target_index = len(session.read_sentences)
                unread = session.read_sentences[session.last_explained_index : target_index]
                newly_processed = "\n\n".join(sentence.text for sentence in unread).strip()
                newly_read_sentences = [
                    {"id": sentence.id, "text": sentence.text} for sentence in unread
                ]

            trailing_context_read_only = _get_trailing_context(
                session.read_sentences,
                session.last_explained_index,
                window=2,
            )
            current_scene_snapshot = (
                session.current_scene.model_dump()
                if session.current_scene is not None
                else None
            )
            unlinked_pairs = _find_unlinked_cooccurring_pairs(session)
            effective_lang: ExplanationLanguage = (
                explanation_language
                if explanation_language is not None
                else session.explanation_language
            )
            graph_snapshot = session.story_graph.model_copy(deep=True)
            overrides_snapshot = session.display_overrides()
            keyterms_snapshot = session.get_keyterms()

        if not newly_processed:
            if explanation_language is not None:
                async with session.lock:
                    session.explanation_language = explanation_language
                    session.last_explained_index = max(session.last_explained_index, target_index)
                    effective_lang = session.explanation_language
                    graph_snapshot = session.story_graph
                    overrides_snapshot = session.display_overrides()
                    keyterms_snapshot = session.get_keyterms()
            return StoryExplainResponse(
                session_id=session.session_id,
                explanation_language=effective_lang,
                story_graph=graph_snapshot,
                locked_name_overrides=overrides_snapshot,
                keyterms=keyterms_snapshot,
                newly_processed_text="",
            )

        lang_en, lang_native = SUPPORTED_LANGUAGE_LABELS[effective_lang]
        system_prompt = (
            f"You are {_companion_label(companion_name)}'s incremental story-graph builder. {NO_SPOILER_RULES}\n"
            f"Write short_bio, relationship labels, basis, events, summary_lines, and scene_context in "
            f"everyday spoken {lang_en} ({lang_native}, BCP-47 {effective_lang}) using its native script.\n"
            "Return ONLY a DELTA of changes from newly_read_sentences: upsert_characters (new or changed "
            "characters only, with optional scene_location and evidence_sentence_ids), add_relationships "
            "(new or upgraded edges with status 'explicit' or 'inferred', confidence 0..1, basis, and "
            "evidence_sentence_ids), invalidate_relationships (edges contradicted by newly_read_sentences), "
            "add_events (new events only), summary_lines (at most 3), and scene_context (or null). "
            "Use trailing_context_read_only ONLY to resolve pronouns and references; never re-emit prior events. "
            "Review unlinked_cooccurring_pairs only as hints — add a relationship ONLY if the read sentences "
            "support it. In summary_lines, briefly hedge any inferred links (e.g. 'seems to know…', "
            "'likely waiting for…') rather than stating guesses as certainty. "
            "Do NOT repeat unchanged characters, edges, or prior events. "
            "Merge pronouns and descriptors (e.g. 'he', 'she', 'the boy', 'वह') into the matching existing "
            "character ID instead of creating duplicate characters. Preserve existing character IDs unchanged. "
            "Return ONLY valid JSON matching the schema."
        )
        user_payload = {
            "explanation_language": effective_lang,
            "explanation_language_name": lang_en,
            "existing_story_graph": graph_snapshot.model_dump(by_alias=True),
            "locked_name_overrides": overrides_snapshot,
            "current_scene": current_scene_snapshot,
            "trailing_context_read_only": trailing_context_read_only,
            "newly_read_sentences": newly_read_sentences,
            "unlinked_cooccurring_pairs": unlinked_pairs,
            "task": (
                "Return ONLY incremental changes from newly_read_sentences as upsert_characters, "
                "add_relationships, invalidate_relationships, add_events, summary_lines, and "
                "scene_context. Cite exact sentence IDs in evidence_sentence_ids. Never rebuild "
                "from scratch or drop existing characters. Keep active characters at most 8, "
                "relationship labels 1-3 words, and summary_lines at most 3. Briefly hedge "
                "inferred links in summary_lines rather than stating guesses as certainty."
            ),
        }
        try:
            patch = await llm_json_fn(
                system_prompt,
                json.dumps(user_payload, ensure_ascii=False, separators=(",", ":")),
                "panna_story_graph_patch",
                STORY_EXPLAIN_JSON_SCHEMA,
                LlmStoryPatch,
                max_tokens=1150,
            )
        except Exception as exc:
            # Never mutate language, index, paragraphs, or existing story map on LLM failure.
            if getattr(exc, "code", None) == "invalid_api_key":
                raise
            async with session.lock:
                return StoryExplainResponse(
                    session_id=session.session_id,
                    explanation_language=session.explanation_language,
                    story_graph=session.story_graph,
                    locked_name_overrides=session.display_overrides(),
                    keyterms=session.get_keyterms(),
                    newly_processed_text="",
                    recovered_from_error=True,
                    warning="Could not analyze the new passage just now; kept your previous story map.",
                )

        # Commit mutations atomically only after llm_json_fn succeeds.
        async with session.lock:
            if cleaned_new:
                session.ensure_can_append_paragraph(cleaned_new)
                appended_at_target = len(session.read_sentences) == target_index
                resolved_id = session.resolve_sentence_id(pending_sentence_id)
                session.read_sentences.append(ReadSentence(id=resolved_id, text=cleaned_new))
                if appended_at_target:
                    session.last_explained_index = len(session.read_sentences)
            else:
                session.last_explained_index = max(session.last_explained_index, target_index)
            if explanation_language is not None:
                session.explanation_language = explanation_language
            graph = self.apply_patch(session, patch)
            return StoryExplainResponse(
                session_id=session.session_id,
                explanation_language=session.explanation_language,
                story_graph=graph,
                locked_name_overrides=session.display_overrides(),
                keyterms=session.get_keyterms(),
                newly_processed_text=newly_processed,
                recovered_from_error=False,
                warning=None,
            )

    async def who_is(
        self,
        session_id: str,
        llm_json_fn: LlmJsonCallable[LlmWhoIsResult],
        *,
        character_ref: str,
        utterance: str | None = None,
        companion_name: str = "Panna",
    ) -> StoryWhoIsResponse:
        """Explain one character strictly from text read aloud so far."""
        key = session_id.strip() or "default"
        existing = self.peek_session(key)
        if existing is not None:
            async with existing.lock:
                lang = existing.explanation_language
                matched = existing.resolve_character(character_ref)
                sentences_snapshot = list(existing.read_sentences)
                has_chars = bool(existing.all_characters)
                graph_snapshot = existing.story_graph.model_copy(deep=True)
                overrides_snapshot = existing.display_overrides()
        else:
            lang = "hi-IN"
            matched = None
            sentences_snapshot = []
            has_chars = False
            graph_snapshot = StoryGraph()
            overrides_snapshot = {}

        context_sentences = _slice_context_for_character(sentences_snapshot, matched)
        read_so_far = "\n\n".join(sentence.text for sentence in context_sentences).strip()
        connected_relationships = []
        if matched is not None:
            connected_relationships = [
                rel.model_dump(by_alias=True)
                for rel in graph_snapshot.relationships
                if rel.source == matched.id or rel.target == matched.id
            ]

        lang_en, lang_native = SUPPORTED_LANGUAGE_LABELS[lang]
        if not read_so_far and not has_chars:
            return StoryWhoIsResponse(
                session_id=key,
                character_id=None,
                canonical_name=None,
                found=False,
                uncertain=False,
                explanation=(
                    "No story lines have been read yet."
                    if lang == "en-IN"
                    else f"({lang_native}) अभी तक कोई कहानी नहीं पढ़ी गई है।"
                ),
                explanation_language=lang,
            )

        system_prompt = (
            f"You are {_companion_label(companion_name)}'s character guide. {NO_SPOILER_RULES}\n"
            f"Answer in everyday spoken {lang_en} ({lang_native}, {lang}) "
            "using its native script in 1 to 2 short sentences. "
            "Use matched_character.scene_location and connected_relationships (including status and basis) "
            "when relevant. If mentioning a relationship with status='inferred', ALWAYS use hedged phrasing "
            "(e.g. 'seems to', 'likely', 'appears to') and never state guesses as certainty. "
            "If the character has NOT appeared in read_text, set found=false and say so plainly. "
            "Return ONLY valid JSON matching the schema."
        )
        user_payload = {
            "explanation_language": lang,
            "requested_character": character_ref,
            "reader_utterance": utterance or "",
            "matched_character": matched.model_dump() if matched else None,
            "connected_relationships": connected_relationships,
            "locked_name_overrides": overrides_snapshot,
            "read_text_so_far": read_so_far,
        }
        result = await llm_json_fn(
            system_prompt,
            json.dumps(user_payload, ensure_ascii=False, separators=(",", ":")),
            "panna_who_is",
            WHO_IS_JSON_SCHEMA,
            LlmWhoIsResult,
            max_tokens=280,
        )
        char_id = matched.id if matched is not None else result.character_id
        canonical = matched.canonical_name if matched is not None else result.canonical_name
        if canonical:
            canonical = _resolve_override(canonical, overrides_snapshot)
        return StoryWhoIsResponse(
            session_id=key,
            character_id=char_id,
            canonical_name=canonical,
            found=result.found or matched is not None,
            uncertain=matched.uncertain if matched is not None else result.uncertain,
            explanation=_apply_text_overrides(result.explanation.strip(), overrides_snapshot),
            explanation_language=lang,
        )

    async def fix_name(
        self,
        session_id: str,
        llm_json_fn: LlmJsonCallable[LlmFixNameResult],
        *,
        utterance: str,
    ) -> StoryFixNameResponse:
        """Extract {old_name, corrected_name}, apply immediately, and lock permanently."""
        key = session_id.strip() or "default"
        session = self.peek_session(key)
        if session is None:
            return StoryFixNameResponse(
                session_id=key,
                old_name="",
                corrected_name="",
                story_graph=StoryGraph(),
                locked_name_overrides={},
                keyterms=[],
                pushed_to_stt=False,
            )
        system_prompt = (
            "Extract the reader's character-name correction from the utterance. "
            "The reader may speak in English, Hindi, Marathi, Hinglish, or another Indian language. "
            "Identify old_name (the wrong spelling currently in the story) and corrected_name "
            "(the spelling the reader wants). Prefer matching known_characters for old_name when applicable. "
            "Also return pronunciation_hint: a short native-script phonetic spelling of corrected_name "
            "in the reader's language (e.g. 'Raavi' -> 'रावी') so text-to-speech pronounces it accurately. "
            "Return ONLY valid JSON matching the schema."
        )
        async with session.lock:
            known_characters = [
                {"id": char.id, "canonical_name": char.canonical_name, "aliases": char.aliases}
                for char in session.all_characters.values()
            ]
            overrides_snapshot = session.display_overrides()

        user_payload = {
            "utterance": utterance,
            "known_characters": known_characters,
            "locked_name_overrides": overrides_snapshot,
        }
        result = await llm_json_fn(
            system_prompt,
            json.dumps(user_payload, ensure_ascii=False, separators=(",", ":")),
            "panna_fix_name",
            FIX_NAME_JSON_SCHEMA,
            LlmFixNameResult,
            max_tokens=180,
        )
        async with session.lock:
            graph = self.apply_name_override(session, result.old_name, result.corrected_name)
            hint = (result.pronunciation_hint or "").strip() or None
            return StoryFixNameResponse(
                session_id=session.session_id,
                old_name=result.old_name.strip(),
                corrected_name=result.corrected_name.strip(),
                story_graph=graph,
                locked_name_overrides=session.display_overrides(),
                keyterms=session.get_keyterms(),
                pushed_to_stt=False,
                pronunciation_hint=hint,
            )

    async def define_word(
        self,
        session_id: str,
        llm_json_fn: LlmJsonCallable[LlmWordMeaning],
        *,
        word: str | None = None,
        utterance: str | None = None,
        target_language: ExplanationLanguage | None = None,
        translate_fn: Callable[[str, str], Awaitable[str]] | None = None,
        companion_name: str = "Panna",
    ) -> DefineWordResponse:
        """Explain one word's meaning in context, grounded only in the sentence just read.

        When `word` is omitted, the LLM identifies the target word from the reader's
        utterance (no keyword or regex extraction). If the LLM fails and `translate_fn`
        is provided, falls back to translating the word into the explanation language.
        """
        key = session_id.strip() or "default"
        existing = self.peek_session(key)
        if existing is not None:
            async with existing.lock:
                session_lang = existing.explanation_language
                sentences_snapshot = list(existing.read_sentences)
                overrides_snapshot = existing.display_overrides()
        else:
            session_lang = "hi-IN"
            sentences_snapshot = []
            overrides_snapshot = {}

        lang: ExplanationLanguage = target_language or session_lang
        cleaned_word = (word or "").strip()
        context_sentences = (
            _slice_context_for_word(sentences_snapshot, cleaned_word)
            if cleaned_word
            else sentences_snapshot[-3:]
        )
        read_so_far = "\n\n".join(sentence.text for sentence in context_sentences).strip()
        lang_en, lang_native = SUPPORTED_LANGUAGE_LABELS[lang]
        target_instruction = (
            f"the single word '{cleaned_word}'"
            if cleaned_word
            else "the word or short phrase the reader is asking about"
        )
        system_prompt = (
            f"You are {_companion_label(companion_name)}'s gentle reading companion. {NO_SPOILER_RULES}\n"
            f"Identify {target_instruction} from the reader's utterance and explain its meaning as used in "
            f"the sentence just read aloud, in EXACTLY 1 short, warm spoken sentence in everyday {lang_en} "
            f"({lang_native}, {lang}) using its native script. Return the identified word in 'word' exactly "
            "as it appears in the story text, and the explanation in 'meaning'. Use ONLY the read text for "
            "context; never add outside plot spoilers. Return ONLY valid JSON matching the schema."
        )
        user_payload = {
            "explanation_language": lang,
            "word": cleaned_word,
            "reader_utterance": utterance or "",
            "read_text_so_far": read_so_far,
            "locked_name_overrides": overrides_snapshot,
        }
        try:
            result = await llm_json_fn(
                system_prompt,
                json.dumps(user_payload, ensure_ascii=False, separators=(",", ":")),
                "panna_word_meaning",
                WORD_MEANING_JSON_SCHEMA,
                LlmWordMeaning,
                max_tokens=180,
            )
            candidate = (result.word or cleaned_word or "").strip()[:120]
            story_word, sentence_id = _locate_word_in_sentences(sentences_snapshot, candidate)
            resolved_word = story_word or candidate or (utterance or "").strip()[:120]
            meaning = _apply_text_overrides(result.meaning.strip(), overrides_snapshot)
            return DefineWordResponse(
                session_id=key,
                word=resolved_word,
                meaning=meaning,
                explanation_language=lang,
                sentence_id=sentence_id,
                recovered_from_error=False,
            )
        except Exception as exc:
            if getattr(exc, "code", None) == "invalid_api_key":
                raise
            if translate_fn is not None and cleaned_word:
                try:
                    translated = await translate_fn(cleaned_word, lang)
                    if translated:
                        story_word, sentence_id = _locate_word_in_sentences(
                            sentences_snapshot, cleaned_word
                        )
                        return DefineWordResponse(
                            session_id=key,
                            word=story_word or cleaned_word,
                            meaning=translated,
                            explanation_language=lang,
                            sentence_id=sentence_id,
                            recovered_from_error=True,
                        )
                except Exception:  # noqa: BLE001, S110 - fallback translation is best-effort
                    pass
            story_word, sentence_id = _locate_word_in_sentences(sentences_snapshot, cleaned_word)
            return DefineWordResponse(
                session_id=key,
                word=story_word or cleaned_word or (utterance or "").strip()[:120],
                meaning=(
                    f"({lang_native}) Could not look up that word just now."
                    if lang != "en-IN"
                    else "Could not look up that word just now."
                ),
                explanation_language=lang,
                sentence_id=sentence_id,
                recovered_from_error=True,
            )

    def apply_translation_patch(
        self,
        session: StorySession,
        translated: LlmTranslatedGraph,
    ) -> StoryGraph:
        """Apply translated labels/bios/events/summary preserving exact IDs and edges."""
        bio_by_id = {
            item.id: item.short_bio.strip()
            for item in translated.characters
            if item.id in session.all_characters and item.short_bio.strip()
        }
        for char_id, new_bio in bio_by_id.items():
            session.all_characters[char_id].short_bio = _apply_text_overrides(
                new_bio,
                session.locked_name_overrides,
            )[:280]

        for rel in translated.relationships:
            edge_key = (rel.source, rel.target)
            if edge_key not in session.all_relationships:
                continue
            existing_rel = session.all_relationships[edge_key]
            trimmed_label = _trim_relationship_label(
                _apply_text_overrides(rel.label, session.locked_name_overrides)
            )
            new_label = trimmed_label or _trim_relationship_label(
                _apply_text_overrides(existing_rel.label, session.locked_name_overrides)
            )
            if not new_label:
                continue
            translated_basis = _apply_text_overrides(
                rel.basis.strip(),
                session.locked_name_overrides,
            )[:120].strip()
            existing_basis = _apply_text_overrides(
                existing_rel.basis.strip(),
                session.locked_name_overrides,
            )[:120].strip()
            session.all_relationships[edge_key] = StoryRelationship(
                source=existing_rel.source,
                target=existing_rel.target,
                label=new_label,
                status=existing_rel.status,
                confidence=existing_rel.confidence,
                basis=translated_basis or existing_basis,
                evidence_sentence_ids=list(existing_rel.evidence_sentence_ids),
            )

        if session.current_scene is not None and translated.scene_context is not None:
            session.current_scene = _merge_scene_context(
                session.current_scene,
                translated.scene_context,
                session.locked_name_overrides,
            )

        if translated.events and len(translated.events) == len(session.all_events):
            session.all_events = [
                _apply_text_overrides(ev.strip(), session.locked_name_overrides) or orig
                for ev, orig in zip(translated.events, session.all_events)
            ]
        elif translated.events:
            # Keep original count bounded cleanly if LLM dropped/added items.
            target_len = len(session.all_events)
            merged_events: list[str] = []
            for idx in range(target_len):
                candidate = (
                    translated.events[idx].strip() if idx < len(translated.events) else ""
                )
                merged_events.append(
                    _apply_text_overrides(candidate, session.locked_name_overrides)
                    if candidate
                    else session.all_events[idx]
                )
            session.all_events = merged_events

        summary = [
            _apply_text_overrides(line.strip(), session.locked_name_overrides)
            for line in translated.summary_lines
            if isinstance(line, str) and line.strip()
        ][:MAX_SUMMARY_LINES]

        return session.rebuild_active_graph(
            summary_lines=summary if summary else session.story_graph.summary_lines
        )

    async def change_language(
        self,
        session_id: str,
        requested_language: str,
        llm_json_fn: LlmJsonCallable[LlmTranslatedGraph] | None = None,
    ) -> StoryLanguageResponse:
        """Switch explanation language persistently and redraw existing map labels/summary.

        If requested_language is unsupported, keeps the current language unchanged and
        returns a polite message in the active explanation language.
        """
        key = session_id.strip() or "default"
        requested = requested_language.strip()
        existing = self.peek_session(key)

        if requested not in SUPPORTED_LANGUAGE_LABELS:
            current_lang: ExplanationLanguage = (
                existing.explanation_language if existing is not None else "hi-IN"
            )
            polite = POLITE_UNSUPPORTED_MESSAGES[current_lang]
            return StoryLanguageResponse(
                session_id=key,
                supported=False,
                changed=False,
                translated=False,
                explanation_language=current_lang,
                requested_language=requested,
                polite_message=polite,
                story_graph=existing.story_graph if existing is not None else StoryGraph(),
                locked_name_overrides=existing.display_overrides() if existing is not None else {},
                keyterms=existing.get_keyterms() if existing is not None else [],
            )

        if existing is None and requested == "hi-IN":
            # Default explanation language needs no persisted session entry.
            return StoryLanguageResponse(
                session_id=key,
                supported=True,
                changed=False,
                translated=False,
                explanation_language="hi-IN",
                requested_language=requested,
                polite_message=None,
                story_graph=StoryGraph(),
                locked_name_overrides={},
                keyterms=[],
            )

        target_lang: ExplanationLanguage = cast(ExplanationLanguage, requested)
        session = existing if existing is not None else self.get_session(key)

        async with session.lock:
            previous_lang = session.explanation_language
            has_graph_content = bool(
                session.all_characters
                or session.all_events
                or session.story_graph.summary_lines
                or session.current_scene is not None
            )

            if not has_graph_content:
                session.explanation_language = target_lang
                return StoryLanguageResponse(
                    session_id=session.session_id,
                    supported=True,
                    changed=(target_lang != previous_lang),
                    translated=False,
                    explanation_language=target_lang,
                    requested_language=requested,
                    polite_message=None,
                    story_graph=session.story_graph,
                    locked_name_overrides=session.display_overrides(),
                    keyterms=session.get_keyterms(),
                )

            if target_lang == previous_lang:
                return StoryLanguageResponse(
                    session_id=session.session_id,
                    supported=True,
                    changed=False,
                    translated=False,
                    explanation_language=target_lang,
                    requested_language=requested,
                    polite_message=None,
                    story_graph=session.story_graph,
                    locked_name_overrides=session.display_overrides(),
                    keyterms=session.get_keyterms(),
                )

            user_payload = {
                "target_language": target_lang,
                "target_language_name": SUPPORTED_LANGUAGE_LABELS[target_lang][0],
                "locked_name_overrides": session.display_overrides(),
                "characters": [
                    {"id": char.id, "canonical_name": char.canonical_name, "short_bio": char.short_bio}
                    for char in session.story_graph.characters
                ],
                "relationships": [
                    rel.model_dump(by_alias=True) for rel in session.story_graph.relationships
                ],
                "events": list(session.all_events),
                "summary_lines": list(session.story_graph.summary_lines),
                "scene_context": (
                    session.current_scene.model_dump()
                    if session.current_scene is not None
                    else None
                ),
            }

        if llm_json_fn is None:
            raise ValueError("LLM translator is required when redrawing an existing story map.")

        lang_en, lang_native = SUPPORTED_LANGUAGE_LABELS[target_lang]
        system_prompt = (
            f"You are Panna's multilingual story-map translator. {NO_SPOILER_RULES}\n"
            f"Translate short_bio, relationship labels (1-3 words), relationship basis (short phrase; "
            f"keep empty string if input basis is empty), events (same order and count), summary_lines "
            f"(max 3 lines), and scene_context (location, mood_or_time, and key_objects; return null "
            f"if input scene_context is null) into everyday spoken {lang_en} ({lang_native}, "
            f"{target_lang}) using that language's native script.\n"
            "CRITICAL: Keep EVERY character `id` and EVERY relationship `(from, to)` pair EXACTLY identical. "
            "Do NOT add, remove, or invent characters, relationships, events, or facts. "
            "Return ONLY valid JSON matching the schema."
        )
        try:
            translated = await llm_json_fn(
                system_prompt,
                json.dumps(user_payload, ensure_ascii=False, separators=(",", ":")),
                "panna_translate_story_graph",
                TRANSLATE_GRAPH_JSON_SCHEMA,
                LlmTranslatedGraph,
                max_tokens=900,
            )
        except Exception as exc:
            if getattr(exc, "code", None) == "invalid_api_key":
                raise
            async with session.lock:
                return StoryLanguageResponse(
                    session_id=session.session_id,
                    supported=True,
                    changed=False,
                    translated=False,
                    explanation_language=session.explanation_language,
                    requested_language=requested,
                    polite_message=None,
                    story_graph=session.story_graph,
                    locked_name_overrides=session.display_overrides(),
                    keyterms=session.get_keyterms(),
                    recovered_from_error=True,
                    warning="Could not redraw the story map in the new language just now; kept the previous map.",
                )
        # Persist the new language only after translation succeeds so failures keep old state intact.
        async with session.lock:
            if (
                not session.all_characters
                and not session.all_events
                and not session.story_graph.summary_lines
                and session.current_scene is None
            ):
                return StoryLanguageResponse(
                    session_id=session.session_id,
                    supported=True,
                    changed=False,
                    translated=False,
                    explanation_language=session.explanation_language,
                    requested_language=requested,
                    polite_message=None,
                    story_graph=session.story_graph,
                    locked_name_overrides=session.display_overrides(),
                    keyterms=session.get_keyterms(),
                    recovered_from_error=False,
                    warning=None,
                )
            session.explanation_language = target_lang
            updated_graph = self.apply_translation_patch(session, translated)
            return StoryLanguageResponse(
                session_id=session.session_id,
                supported=True,
                changed=True,
                translated=True,
                explanation_language=target_lang,
                requested_language=requested,
                polite_message=None,
                story_graph=updated_graph,
                locked_name_overrides=session.display_overrides(),
                keyterms=session.get_keyterms(),
                recovered_from_error=False,
                warning=None,
            )

    async def reset_session_preserve_language(self, session_id: str, *, keep_language: bool = True) -> None:
        key = session_id.strip() or "default"
        if not keep_language:
            self._sessions.pop(key, None)
            return
        existing = self.peek_session(key)
        if existing is None:
            return
        async with existing.lock:
            # Reset fields in place so other coroutines share the same asyncio.Lock instance.
            existing.read_sentences.clear()
            existing.next_sentence_seq = 1
            existing.last_explained_index = 0
            existing.story_graph = StoryGraph()
            existing.all_characters.clear()
            existing.character_recency.clear()
            existing.all_relationships.clear()
            existing.all_events.clear()
            existing.current_scene = None
            existing.locked_name_overrides.clear()
            existing.locked_character_ids.clear()
            existing.next_char_seq = 1
            existing.update_tick = 0
            existing.last_accessed = time.monotonic()

    def _build_recall_static_prefix(
        self,
        lang: ExplanationLanguage,
        overrides: dict[str, str],
        sentences: list[ReadSentence],
        companion_name: str = "Panna",
    ) -> str:
        """Byte-identical static prefix shared across recall turns 1–4 for prefix caching.

        Contains NO_SPOILER_RULES, explanation_language, locked_name_overrides, and the
        compact numbered [sN] transcript. Never interpolates per-turn changing fields.
        """
        lang_en, lang_native = SUPPORTED_LANGUAGE_LABELS[lang]
        transcript = "\n".join(f"[{s.id}] {s.text}" for s in sentences)
        return (
            f"You are {_companion_label(companion_name)}'s gentle reading companion. {NO_SPOILER_RULES}\n"
            f"explanation_language: {lang} ({lang_en} / {lang_native}). "
            f"Write all output in everyday spoken {lang_en} ({lang_native}) using its native script.\n"
            f"locked_name_overrides: {json.dumps(overrides, ensure_ascii=False, separators=(',', ':'))}\n"
            f"chapter_transcript:\n{transcript}"
        )

    async def generate_recall_questions(
        self,
        session_id: str,
        llm_json_fn: LlmJsonCallable[LlmRecallQuestions],
        *,
        companion_name: str = "Panna",
    ) -> RecallStartResponse:
        """Generate 3 short spoiler-free recall questions strictly from read_paragraphs."""
        key = session_id.strip() or "default"
        existing = self.peek_session(key)
        if existing is not None:
            async with existing.lock:
                lang = existing.explanation_language
                sentences_snapshot = list(existing.read_sentences)
                overrides_snapshot = existing.display_overrides()
        else:
            lang = "hi-IN"
            sentences_snapshot = []
            overrides_snapshot = {}

        read_so_far = "\n\n".join(sentence.text for sentence in sentences_snapshot).strip()
        if not read_so_far:
            return RecallStartResponse(
                session_id=key,
                explanation_language=lang,
                has_story=False,
                questions=[],
                closing_message=RECALL_NO_STORY_MESSAGES[lang],
                recovered_from_error=False,
            )

        static_prefix = self._build_recall_static_prefix(
            lang, overrides_snapshot, sentences_snapshot, companion_name
        )
        dynamic_task = json.dumps(
            {"task": "generate_3_recall_questions"},
            ensure_ascii=False,
            separators=(",", ":"),
        )
        try:
            result = await llm_json_fn(
                static_prefix,
                dynamic_task,
                "panna_recall_questions",
                RECALL_QUESTIONS_JSON_SCHEMA,
                LlmRecallQuestions,
                max_tokens=400,
            )
            cleaned = [
                _apply_text_overrides(q.strip(), overrides_snapshot)
                for q in result.questions
                if isinstance(q, str) and q.strip()
            ][:3]
            if not cleaned:
                raise ValueError("LLM returned zero recall questions")
            return RecallStartResponse(
                session_id=key,
                explanation_language=lang,
                has_story=True,
                questions=cleaned,
                closing_message=RECALL_COMPLETE_MESSAGES[lang],
                recovered_from_error=False,
            )
        except Exception as exc:
            if getattr(exc, "code", None) == "invalid_api_key":
                raise
            return RecallStartResponse(
                session_id=key,
                explanation_language=lang,
                has_story=True,
                questions=[],
                closing_message=RECALL_COMPLETE_MESSAGES[lang],
                recovered_from_error=True,
            )

    async def evaluate_recall_answer(
        self,
        session_id: str,
        llm_json_fn: LlmJsonCallable[LlmRecallFeedback],
        *,
        question: str,
        answer: str,
        question_index: int,
        companion_name: str = "Panna",
    ) -> RecallFeedbackResponse:
        """Give a concise, warm 1-sentence spoken response strictly grounded in read_paragraphs."""
        key = session_id.strip() or "default"
        existing = self.peek_session(key)
        if existing is not None:
            async with existing.lock:
                lang = existing.explanation_language
                sentences_snapshot = list(existing.read_sentences)
                overrides_snapshot = existing.display_overrides()
        else:
            lang = "hi-IN"
            sentences_snapshot = []
            overrides_snapshot = {}

        valid_ids = {sentence.id for sentence in sentences_snapshot}
        static_prefix = self._build_recall_static_prefix(
            lang, overrides_snapshot, sentences_snapshot, companion_name
        )
        dynamic_task = json.dumps(
            {
                "task": "evaluate_recall_answer",
                "question": question,
                "reader_answer": answer,
                "instructions": (
                    "Reply with 1 warm spoken sentence, correct (bool), and evidence_sentence_id "
                    "(the [sN] id proving the answer, or null)."
                ),
            },
            ensure_ascii=False,
            separators=(",", ":"),
        )
        try:
            result = await llm_json_fn(
                static_prefix,
                dynamic_task,
                "panna_recall_feedback",
                RECALL_FEEDBACK_JSON_SCHEMA,
                LlmRecallFeedback,
                max_tokens=280,
            )
            feedback = _apply_text_overrides(result.feedback.strip(), overrides_snapshot)
            evidence_id = result.evidence_sentence_id
            if evidence_id is not None and evidence_id not in valid_ids:
                evidence_id = None
            return RecallFeedbackResponse(
                session_id=key,
                explanation_language=lang,
                question_index=question_index,
                feedback=feedback,
                is_last=(question_index >= 2),
                correct=result.correct,
                evidence_sentence_id=evidence_id,
                recovered_from_error=False,
            )
        except Exception as exc:
            if getattr(exc, "code", None) == "invalid_api_key":
                raise
            return RecallFeedbackResponse(
                session_id=key,
                explanation_language=lang,
                question_index=question_index,
                feedback=RECALL_FALLBACK_FEEDBACK[lang],
                is_last=(question_index >= 2),
                recovered_from_error=True,
            )
