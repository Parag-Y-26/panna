"""Sarvam AI settings, endpoint constants, and saaras:v4 realtime WS proxy."""

from __future__ import annotations

import asyncio
import base64
import io
import json
import logging
import os
import re
import time
import wave
from collections.abc import Awaitable, Callable, Iterable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, TypeVar
from urllib.parse import urlencode

import httpx
import websockets
from dotenv import load_dotenv
from pydantic import BaseModel, ValidationError
from schemas import (
    AppStateName,
    ConfirmCloseResponse,
    ErrorEvent,
    ExplanationLanguage,
    IntentName,
    IntentResponse,
    StatusEvent,
    TargetLanguage,
    TranscriptEvent,
    sanitize_keyterms,
    utc_now_iso,
)
from websockets.asyncio.client import ClientConnection
from websockets.asyncio.client import connect as ws_connect
from websockets.exceptions import InvalidStatus, WebSocketException

TModel = TypeVar("TModel", bound=BaseModel)

logger = logging.getLogger("panna.sarvam")

BACKEND_DIR = Path(__file__).resolve().parent
ENV_FILE = BACKEND_DIR / ".env"

# Official Sarvam endpoints and models (Odia TTS/Prism code is od-IN, never or-IN).
SARVAM_STT_WS_URL = "wss://api.sarvam.ai/speech-to-text-realtime/ws"
SARVAM_STT_MODEL = "saaras:v4"
SARVAM_PRISM_URL = "https://api.sarvam.ai/v2/systemone"
SARVAM_PRISM_MODEL = "sarvam-prism"
SARVAM_CHAT_URL = "https://api.sarvam.ai/v2/chat/completions"
SARVAM_LLM_MODEL = "sarvam-105b"
# Latency-sensitive low-output JSON routes use the faster conversational model by default.
SARVAM_FAST_CHAT_MODEL = "sarvam-105b-conversations"
SARVAM_TTS_URL = "https://api.sarvam.ai/text-to-speech"
SARVAM_TRANSLATE_URL = "https://api.sarvam.ai/translate"
SARVAM_TEXT_LID_URL = "https://api.sarvam.ai/text-lid"
SARVAM_TRANSLATE_MODEL = "mayura:v1"
SARVAM_TTS_STREAM_URL = "https://api.sarvam.ai/text-to-speech/stream"
SARVAM_TTS_MODEL = "bulbul:v4-flash"
SARVAM_TTS_DEFAULT_SPEAKER = "shubh_enhi_ads"
SARVAM_TTS_MAX_CHARS = 2400
ODIA_LANGUAGE_CODE = "od-IN"

# Verified bulbul:v4-flash persona speaker IDs (`<name>_<language>_<style>`).
# Never use bare bulbul:v3 short names (e.g. "roopa") — they return HTTP 400 on v4-flash.
# No dedicated ml/od v4 personas exist in the catalog, so both use the verified
# cross-language v4 persona `roopa_hi_narration`.
BULBUL_SPEAKERS_BY_LANGUAGE: dict[ExplanationLanguage, str] = {
    "hi-IN": "roopa_hi_narration",
    "bn-IN": "roopa_bn_conversational",
    "gu-IN": "pooja_gu_conversational",
    "kn-IN": "chaitra_kn_narration",
    "ml-IN": "roopa_hi_narration",
    "mr-IN": "mrunal_mr_narration",
    "od-IN": "roopa_hi_narration",
    "pa-IN": "harpreet_pa_narration",
    "ta-IN": "gokul_ta_narration",
    "te-IN": "kavitha_te_narration",
    "en-IN": "aditi_en_stories",
}

PLACEHOLDER_KEYS = {"", "your_sarvam_api_key_here", "replace_me"}
DEFAULT_CORS_ORIGINS = ["http://localhost:5173", "http://127.0.0.1:5173"]
DEFAULT_SLEEP_TIMEOUT_SECONDS = 120
DEFAULT_INTENT_CONFIDENCE_THRESHOLD = 0.7

# Per-intent Prism confidence thresholds (tunable after running eval_prism.py).
# `close` is stricter so quoted story dialogue never prematurely closes the book.
INTENT_THRESHOLD_CLOSE = 0.85
INTENT_THRESHOLD_DEFAULT = 0.70
INTENT_THRESHOLDS: dict[IntentName, float] = {
    "story": 0.0,
    "explain": INTENT_THRESHOLD_DEFAULT,
    "change_language": INTENT_THRESHOLD_DEFAULT,
    "who_is": INTENT_THRESHOLD_DEFAULT,
    "fix_name": INTENT_THRESHOLD_DEFAULT,
    "define_word": INTENT_THRESHOLD_DEFAULT,
    "create_page": INTENT_THRESHOLD_DEFAULT,
    "go_to_index": INTENT_THRESHOLD_DEFAULT,
    "pause": INTENT_THRESHOLD_DEFAULT,
    "resume": INTENT_THRESHOLD_DEFAULT,
    "close": INTENT_THRESHOLD_CLOSE,
}
DEFAULT_RATE_LIMIT_LLM_PER_IP = 60
# Global caps protect the shared 1,000-credit hackathon budget from spikes/abandoned tabs.
DEFAULT_RATE_LIMIT_LLM_GLOBAL = 120
DEFAULT_RATE_LIMIT_TTS_PER_IP = 20
DEFAULT_RATE_LIMIT_TTS_GLOBAL = 60
DEFAULT_RATE_LIMIT_PARAGRAPH_PER_IP = 120
DEFAULT_RATE_LIMIT_PARAGRAPH_GLOBAL = 600
DEFAULT_RATE_LIMIT_STATE_PER_IP = 120
DEFAULT_RATE_LIMIT_STATE_GLOBAL = 600
DEFAULT_RATE_LIMIT_RESET_PER_IP = 30
DEFAULT_RATE_LIMIT_RESET_GLOBAL = 150
DEFAULT_RATE_LIMIT_NEW_SESSION_PER_IP = 5
STT_SAMPLE_RATE = 16000
STT_ENCODING = "linear16"
STT_LANGUAGE_CODE = "auto"
STT_MODE = "codemix"
MAX_AUDIO_CHUNK_BYTES = 16_000
# saaras:v4 Realtime expects `or-IN` for Odia, while TTS/Prism/Translate use `od-IN`.
STT_ODIA_LANGUAGE_CODE = "or-IN"


def normalize_outbound_stt_lang_code(language_code: str | None) -> str:
    """Map Panna's canonical internal language codes to saaras:v4 Realtime codes."""
    cleaned = (language_code or "").strip()
    if not cleaned:
        return STT_LANGUAGE_CODE
    if cleaned.casefold() == ODIA_LANGUAGE_CODE.casefold():
        return STT_ODIA_LANGUAGE_CODE
    return cleaned


def normalize_inbound_stt_lang_code(language_code: object) -> str | None:
    """Map saaras:v4 Realtime language tags back to Panna's canonical internal codes."""
    if not isinstance(language_code, str):
        return None
    cleaned = language_code.strip()
    if not cleaned:
        return None
    if cleaned.casefold() == STT_ODIA_LANGUAGE_CODE.casefold():
        return ODIA_LANGUAGE_CODE
    return cleaned


def _parse_language_probability(payload: dict[str, Any]) -> float | None:
    """Extract saaras:v4 detection confidence from `language_confidence` or `language_probability`."""
    raw = payload.get("language_confidence")
    if raw is None:
        raw = payload.get("language_probability")
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        return None
    value = float(raw)
    if value != value:  # NaN
        return None
    return max(0.0, min(1.0, value))

ServerEvent = TranscriptEvent | StatusEvent | ErrorEvent
EventCallback = Callable[[ServerEvent], Awaitable[None]]

ALLOWED_INTENTS: tuple[IntentName, ...] = (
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
)

SUPPORTED_LANGUAGE_CRITERIA: dict[TargetLanguage, str] = {
    "hi-IN": "The reader wants the assistant to understand or respond in Hindi (हिन्दी).",
    "bn-IN": "The reader wants the assistant to understand or respond in Bengali/Bangla (বাংলা).",
    "gu-IN": "The reader wants the assistant to understand or respond in Gujarati (ગુજરાતી).",
    "kn-IN": "The reader wants the assistant to understand or respond in Kannada (ಕನ್ನಡ).",
    "ml-IN": "The reader wants the assistant to understand or respond in Malayalam (മലയാളം).",
    "mr-IN": "The reader wants the assistant to understand or respond in Marathi (मराठी).",
    "od-IN": "The reader wants the assistant to understand or respond in Odia/Oriya (ଓଡ଼ିଆ).",
    "pa-IN": "The reader wants the assistant to understand or respond in Punjabi (ਪੰਜਾਬੀ).",
    "ta-IN": "The reader wants the assistant to understand or respond in Tamil (தமிழ்).",
    "te-IN": "The reader wants the assistant to understand or respond in Telugu (తెలుగు).",
    "en-IN": "The reader wants the assistant to understand or respond in English.",
    "unsupported": (
        "The reader wants a language outside the 11 supported languages (for example French, Spanish, "
        "German, Japanese), or expresses a language preference without naming any supported language."
    ),
}

# Semantic speech-act definitions only. Never add fixed trigger words or phrase lists:
# `sarvam-prism` must infer communicative goal, addressee, and context across scripts.
INTENT_CRITERIA: dict[IntentName, str] = {
    "story": (
        "Default. The speaker is reading book prose aloud, narrating the story, or voicing in-story "
        "character dialogue that is NOT addressed to the assistant. Quoted speech, dialogue tags, "
        "characters giving commands or talking about languages inside the story, and any utterance whose "
        "addressee is another character or the narrative itself belong here. When genuinely unsure, pick story."
    ),
    "explain": (
        "The reader is addressing the assistant to make sense of the story just read or to see it laid out: "
        "asking what happened, requesting a recap, summary, or simpler explanation of the scene, or asking "
        "the assistant to visualize, diagram, map, chart, or draw the characters and relationships from the "
        "story so far. The communicative goal is understanding or seeing the narrative, not changing "
        "language, defining one word, or identifying a single character."
    ),
    "change_language": (
        "The reader is addressing the assistant about the language of understanding or response: requesting "
        "a different explanation language, signaling which language they are speaking or want to hear, or "
        "expressing frustration that the assistant is not understanding or responding in their language. "
        "Includes indirect statements and complaints, not only direct imperatives. NEVER for characters "
        "discussing languages inside the story."
    ),
    "who_is": (
        "The reader is addressing the assistant to ask about a person or character in the story: who someone "
        "is, what role they play, or which character is being referred to. The goal is identifying a story "
        "character, not explaining the plot or defining a word."
    ),
    "fix_name": (
        "The reader is addressing the assistant to correct how a character's name is heard, spelled, or "
        "displayed: stating the right name, rejecting a wrong name, or clarifying pronunciation. The goal is "
        "repairing a name, not asking who a character is. NEVER for in-story dialogue where a character "
        "states or lies about their own name."
    ),
    "define_word": (
        "The reader is addressing the assistant to ask what a particular word or phrase means, as used in "
        "the story just read, optionally requesting the meaning in a particular language. The goal is "
        "vocabulary meaning, not plot explanation or character identity."
    ),
    "create_page": (
        "The speaker is addressing the assistant to start a fresh or blank page, turn to a new sheet, or "
        "begin reading or writing on a separate page. The goal is opening a new page, in any language, "
        "dialect, script, or Romanized form. NEVER for story prose that merely mentions a page or paper, "
        "and NEVER for requests to draw, diagram, or visualize the story."
    ),
    "go_to_index": (
        "The speaker is addressing the assistant to view the table of contents, page list, or index of "
        "pages. The goal is navigating to the index or contents view, in any language, dialect, script, or "
        "Romanized form. NEVER for story prose that merely mentions an index or list."
    ),
    "pause": (
        "The reader is addressing the assistant to pause or hold the reading/listening briefly. The goal is "
        "a temporary stop, not ending the book for the day. NEVER for in-story dialogue that says stop or "
        "wait to another character."
    ),
    "resume": (
        "The reader is addressing the assistant to continue or resume reading/listening after a pause. "
        "Especially likely when app_state is PAUSED. The goal is continuing, not starting a new page or "
        "closing the book."
    ),
    "close": (
        "The reader is addressing the assistant to stop or close the book for today, ending the reading "
        "session. In CONFIRM_CLOSE, a clear confirmation or refusal of closing maps here. NEVER for "
        "in-story dialogue or characters ending a conversation inside the story."
    ),
}


def build_intent_criteria(companion_name: str = "Panna") -> dict[IntentName, str]:
    """Return INTENT_CRITERIA with the companion's custom name substituted for 'Panna'."""
    name = (companion_name or "Panna").strip() or "Panna"
    if name.casefold() == "panna":
        return dict(INTENT_CRITERIA)
    return {
        intent: text.replace("Panna", name)
        for intent, text in INTENT_CRITERIA.items()
    }


@dataclass(frozen=True)
class BackendSettings:
    """Runtime settings loaded from backend/.env and process environment."""

    sarvam_api_key: str | None
    sarvam_stt_model: str
    sarvam_prism_model: str
    sarvam_llm_model: str
    intent_confidence_threshold: float
    cors_origins: list[str]
    sleep_timeout_seconds: int
    env_file_exists: bool
    env: str = "development"
    sarvam_fast_chat_model: str = "sarvam-105b-conversations"
    rate_limit_llm_per_ip: int = DEFAULT_RATE_LIMIT_LLM_PER_IP
    rate_limit_llm_global: int = DEFAULT_RATE_LIMIT_LLM_GLOBAL
    rate_limit_tts_per_ip: int = DEFAULT_RATE_LIMIT_TTS_PER_IP
    rate_limit_tts_global: int = DEFAULT_RATE_LIMIT_TTS_GLOBAL
    rate_limit_paragraph_per_ip: int = DEFAULT_RATE_LIMIT_PARAGRAPH_PER_IP
    rate_limit_paragraph_global: int = DEFAULT_RATE_LIMIT_PARAGRAPH_GLOBAL
    rate_limit_state_per_ip: int = DEFAULT_RATE_LIMIT_STATE_PER_IP
    rate_limit_state_global: int = DEFAULT_RATE_LIMIT_STATE_GLOBAL
    rate_limit_reset_per_ip: int = DEFAULT_RATE_LIMIT_RESET_PER_IP
    rate_limit_reset_global: int = DEFAULT_RATE_LIMIT_RESET_GLOBAL
    rate_limit_new_session_per_ip: int = DEFAULT_RATE_LIMIT_NEW_SESSION_PER_IP

    @property
    def has_api_key(self) -> bool:
        return bool(self.sarvam_api_key)


def _parse_probability(raw: str | None, default: float) -> float:
    if not raw:
        return default
    try:
        value = float(raw.strip())
    except ValueError:
        return default
    if 0.0 < value <= 1.0:
        return value
    return default


def _parse_cors_origins(raw: str | None) -> list[str]:
    is_production = os.getenv("ENV", "").strip().lower() == "production"
    if not raw:
        # In production without explicit CORS_ORIGINS, allow same-origin only (never localhost:5173).
        return [] if is_production else list(DEFAULT_CORS_ORIGINS)
    origins = [
        item.strip().rstrip("/")
        for item in raw.split(",")
        if item.strip() and item.strip() != "*"
    ]
    if origins:
        return origins
    return [] if is_production else list(DEFAULT_CORS_ORIGINS)


def _parse_positive_int(raw: str | None, default: int) -> int:
    if not raw:
        return default
    try:
        value = int(raw.strip())
    except ValueError:
        return default
    return value if value > 0 else default


@lru_cache(maxsize=1)
def load_settings() -> BackendSettings:
    """Load environment configuration once per process (no per-request .env disk I/O)."""
    env_exists = ENV_FILE.is_file()
    if env_exists:
        load_dotenv(ENV_FILE, override=False)

    raw_key = os.getenv("SARVAM_API_KEY", "").strip()
    api_key = None if raw_key.lower() in PLACEHOLDER_KEYS else raw_key

    configured_model = os.getenv("SARVAM_STT_MODEL", SARVAM_STT_MODEL).strip()
    stt_model = configured_model or SARVAM_STT_MODEL
    prism_model = os.getenv("SARVAM_PRISM_MODEL", SARVAM_PRISM_MODEL).strip() or SARVAM_PRISM_MODEL
    llm_model = os.getenv("SARVAM_LLM_MODEL", SARVAM_LLM_MODEL).strip() or SARVAM_LLM_MODEL
    fast_chat_model = (
        os.getenv("SARVAM_FAST_CHAT_MODEL", SARVAM_FAST_CHAT_MODEL).strip()
        or SARVAM_FAST_CHAT_MODEL
    )
    env_name = os.getenv("ENV", "").strip().lower() or "development"

    return BackendSettings(
        sarvam_api_key=api_key,
        sarvam_stt_model=stt_model,
        sarvam_prism_model=prism_model,
        sarvam_llm_model=llm_model,
        sarvam_fast_chat_model=fast_chat_model,
        intent_confidence_threshold=_parse_probability(
            os.getenv("INTENT_CONFIDENCE_THRESHOLD"),
            DEFAULT_INTENT_CONFIDENCE_THRESHOLD,
        ),
        cors_origins=_parse_cors_origins(os.getenv("CORS_ORIGINS")),
        sleep_timeout_seconds=_parse_positive_int(
            os.getenv("SLEEP_TIMEOUT_SECONDS"),
            DEFAULT_SLEEP_TIMEOUT_SECONDS,
        ),
        env_file_exists=env_exists,
        env=env_name,
        rate_limit_llm_per_ip=_parse_positive_int(
            os.getenv("RATE_LIMIT_LLM_PER_IP"),
            DEFAULT_RATE_LIMIT_LLM_PER_IP,
        ),
        rate_limit_llm_global=_parse_positive_int(
            os.getenv("RATE_LIMIT_LLM_GLOBAL"),
            DEFAULT_RATE_LIMIT_LLM_GLOBAL,
        ),
        rate_limit_tts_per_ip=_parse_positive_int(
            os.getenv("RATE_LIMIT_TTS_PER_IP"),
            DEFAULT_RATE_LIMIT_TTS_PER_IP,
        ),
        rate_limit_tts_global=_parse_positive_int(
            os.getenv("RATE_LIMIT_TTS_GLOBAL"),
            DEFAULT_RATE_LIMIT_TTS_GLOBAL,
        ),
        rate_limit_paragraph_per_ip=_parse_positive_int(
            os.getenv("RATE_LIMIT_PARAGRAPH_PER_IP"),
            DEFAULT_RATE_LIMIT_PARAGRAPH_PER_IP,
        ),
        rate_limit_paragraph_global=_parse_positive_int(
            os.getenv("RATE_LIMIT_PARAGRAPH_GLOBAL"),
            DEFAULT_RATE_LIMIT_PARAGRAPH_GLOBAL,
        ),
        rate_limit_state_per_ip=_parse_positive_int(
            os.getenv("RATE_LIMIT_STATE_PER_IP"),
            DEFAULT_RATE_LIMIT_STATE_PER_IP,
        ),
        rate_limit_state_global=_parse_positive_int(
            os.getenv("RATE_LIMIT_STATE_GLOBAL"),
            DEFAULT_RATE_LIMIT_STATE_GLOBAL,
        ),
        rate_limit_reset_per_ip=_parse_positive_int(
            os.getenv("RATE_LIMIT_RESET_PER_IP"),
            DEFAULT_RATE_LIMIT_RESET_PER_IP,
        ),
        rate_limit_reset_global=_parse_positive_int(
            os.getenv("RATE_LIMIT_RESET_GLOBAL"),
            DEFAULT_RATE_LIMIT_RESET_GLOBAL,
        ),
        rate_limit_new_session_per_ip=_parse_positive_int(
            os.getenv("RATE_LIMIT_NEW_SESSION_PER_IP"),
            DEFAULT_RATE_LIMIT_NEW_SESSION_PER_IP,
        ),
    )


def clear_settings_cache() -> None:
    """Clear the cached settings; call after patching env vars in tests."""
    load_settings.cache_clear()


DEFAULT_HTTP_TIMEOUT_SECONDS = 30.0
DEFAULT_HTTP_MAX_CONNECTIONS = 100
DEFAULT_HTTP_MAX_KEEPALIVE_CONNECTIONS = 20


def create_shared_http_client() -> httpx.AsyncClient:
    """Build the pooled AsyncClient owned by FastAPI's lifespan."""
    limits = httpx.Limits(
        max_connections=DEFAULT_HTTP_MAX_CONNECTIONS,
        max_keepalive_connections=DEFAULT_HTTP_MAX_KEEPALIVE_CONNECTIONS,
    )
    return httpx.AsyncClient(
        timeout=httpx.Timeout(DEFAULT_HTTP_TIMEOUT_SECONDS),
        limits=limits,
    )


@asynccontextmanager
async def _http_client_scope(client: httpx.AsyncClient | None, timeout: float):
    """Reuse the shared pooled client, or create a short-lived one for CLI scripts.

    Yields (client, per_request_timeout); per_request_timeout is None for the
    standalone client because its timeout is already configured at construction.
    """
    if client is not None:
        yield client, timeout
        return
    async with httpx.AsyncClient(timeout=timeout) as standalone:
        yield standalone, None


async def _post_json(
    client: httpx.AsyncClient,
    url: str,
    *,
    headers: dict[str, str],
    payload: dict[str, Any],
    timeout: float | None,
) -> httpx.Response:
    if timeout is None:
        return await client.post(url, headers=headers, json=payload)
    return await client.post(url, headers=headers, json=payload, timeout=timeout)


def build_saaras_ws_url(
    keyterms: Iterable[str] | None = None,
    *,
    model: str = SARVAM_STT_MODEL,
    language_code: str = STT_LANGUAGE_CODE,
    mode: str = STT_MODE,
) -> str:
    """Build the Sarvam saaras:v4 realtime STT WebSocket URL with optional keyterms."""
    params: dict[str, str] = {
        "model": model,
        "language_code": normalize_outbound_stt_lang_code(language_code),
        "mode": mode if mode in ("codemix", "transcribe") else STT_MODE,
        "sample_rate": str(STT_SAMPLE_RATE),
        "encoding": STT_ENCODING,
    }
    if keyterms is not None:
        sanitized = sanitize_keyterms(keyterms)
        if sanitized:
            params["keyterms"] = json.dumps(sanitized, ensure_ascii=False, separators=(",", ":"))
    return f"{SARVAM_STT_WS_URL}?{urlencode(params)}"


def parse_upstream_event(
    raw_message: str | bytes,
    *,
    last_final_monotonic: float | None,
    now_monotonic: float,
) -> tuple[ServerEvent | None, float | None]:
    """Translate one Sarvam realtime JSON frame into a typed Panna event.

    Returns (event_or_none, updated_last_final_monotonic).
    """
    if isinstance(raw_message, bytes):
        return None, last_final_monotonic

    try:
        payload: Any = json.loads(raw_message)
    except json.JSONDecodeError:
        return None, last_final_monotonic

    if not isinstance(payload, dict):
        return None, last_final_monotonic

    event_name = payload.get("event")
    if event_name == "session.end":
        # Audit real billed STT seconds (saaras:v4 bills per minute of audio).
        duration = payload.get("audio_duration_s")
        if duration is None:
            duration = payload.get("duration_s")
        logger.info("saaras session.end audio_duration_s=%s", duration)
        return None, last_final_monotonic

    if event_name == "session.begin":
        return (
            StatusEvent(
                status="connected",
                message="Connected to Sarvam realtime STT.",
                timestamp=utc_now_iso(),
            ),
            last_final_monotonic,
        )

    if event_name == "transcript.partial":
        text = payload.get("text")
        if not isinstance(text, str):
            return None, last_final_monotonic
        detected_language = normalize_inbound_stt_lang_code(
            payload.get("language") or payload.get("language_code")
        )
        return (
            TranscriptEvent(
                type="partial",
                text=text,
                pause_ms=0,
                language_code=detected_language,
                language_probability=_parse_language_probability(payload),
                timestamp=utc_now_iso(),
            ),
            last_final_monotonic,
        )

    if event_name == "transcript.final":
        text = payload.get("text")
        if not isinstance(text, str):
            return None, last_final_monotonic
        cleaned_text = text.strip()
        if not cleaned_text:
            return None, last_final_monotonic
        pause_ms = (
            0
            if last_final_monotonic is None
            else max(0, int((now_monotonic - last_final_monotonic) * 1000))
        )
        detected_language = normalize_inbound_stt_lang_code(
            payload.get("language") or payload.get("language_code")
        )
        return (
            TranscriptEvent(
                type="final",
                text=cleaned_text,
                pause_ms=pause_ms,
                language_code=detected_language,
                language_probability=_parse_language_probability(payload),
                timestamp=utc_now_iso(),
            ),
            now_monotonic,
        )

    if event_name == "error":
        code = str(payload.get("code") or "upstream_error")
        message = str(payload.get("message") or "Sarvam STT returned an error.")
        return (
            ErrorEvent(
                code=code,
                message=message,
                timestamp=utc_now_iso(),
            ),
            last_final_monotonic,
        )

    return None, last_final_monotonic


class SaarasRealtimeProxy:
    """In-memory bidirectional proxy to Sarvam saaras:v4 realtime STT.

    Never writes audio bytes to disk and never logs or exposes the API key.
    """

    def __init__(
        self,
        *,
        api_key: str,
        emit_event: EventCallback,
        model: str = SARVAM_STT_MODEL,
        keyterms: Iterable[str] | None = None,
        language_code: str | None = STT_LANGUAGE_CODE,
        mode: str = STT_MODE,
    ) -> None:
        self._api_key = api_key
        self._emit_event = emit_event
        self._model = model
        self._language_code = normalize_outbound_stt_lang_code(language_code)
        self._mode = mode if mode in ("codemix", "transcribe") else STT_MODE
        self._keyterms: list[str] = sanitize_keyterms(keyterms or [])
        self._ws: ClientConnection | None = None
        self._reader_task: asyncio.Task[None] | None = None
        self._last_final_monotonic: float | None = None
        self._generation = 0
        self._closed = False
        self._lock = asyncio.Lock()
        self._connect_lock = asyncio.Lock()

    async def _connect_unlocked(self) -> bool:
        """Open (or reopen) the upstream Sarvam WebSocket; caller must hold _connect_lock."""
        async with self._lock:
            if self._closed:
                return False
            self._generation += 1
            generation = self._generation
            previous_ws = self._ws
            previous_task = self._reader_task
            self._ws = None
            self._reader_task = None
            keyterms_snapshot = list(self._keyterms)

        await self._close_socket(previous_ws, previous_task)

        url = build_saaras_ws_url(
            keyterms_snapshot,
            model=self._model,
            language_code=self._language_code,
            mode=self._mode,
        )
        headers = {"api-subscription-key": self._api_key}
        try:
            upstream = await ws_connect(
                url,
                additional_headers=headers,
                open_timeout=10,
                ping_interval=20,
                ping_timeout=20,
            )
        except InvalidStatus as exc:
            status_code = exc.response.status_code
            code = "invalid_api_key" if status_code in (401, 403) else "upstream_connect_failed"
            await self._emit_event(
                ErrorEvent(
                    code=code,
                    message=f"Sarvam STT rejected connection (HTTP {status_code}).",
                )
            )
            await self._emit_event(
                StatusEvent(
                    status="error",
                    message="Unable to connect to Sarvam realtime STT.",
                )
            )
            return False
        except (WebSocketException, OSError, TimeoutError) as exc:
            await self._emit_event(
                ErrorEvent(
                    code="upstream_unreachable",
                    message=f"Failed to reach Sarvam STT ({type(exc).__name__}).",
                )
            )
            await self._emit_event(
                StatusEvent(
                    status="error",
                    message="Unable to reach Sarvam realtime STT.",
                )
            )
            return False

        should_close_new = False
        async with self._lock:
            if self._closed or generation != self._generation:
                should_close_new = True
            else:
                self._ws = upstream
                self._reader_task = asyncio.create_task(
                    self._read_upstream(upstream, generation),
                    name=f"saaras-reader-{generation}",
                )
        if should_close_new:
            await self._close_socket(upstream, None)
            return False
        return True

    async def connect(self) -> bool:
        """Open (or reopen) the upstream Sarvam WebSocket connection."""
        async with self._connect_lock:
            return await self._connect_unlocked()

    async def update_keyterms(
        self,
        keyterms: Iterable[str],
        *,
        language_code: str | None = None,
        mode: str | None = None,
    ) -> bool:
        """Update keyterms (and optionally language/mode) live via `config.update`.

        Falls back to a reconnect only when no upstream socket is open (e.g. after an
        unexpected drop). Never emits a `reconnecting` status for a normal keyterm update.
        """
        sanitized = sanitize_keyterms(keyterms)
        normalized_language = (
            normalize_outbound_stt_lang_code(language_code)
            if language_code is not None
            else None
        )
        normalized_mode = mode if mode in ("codemix", "transcribe") else None
        async with self._connect_lock:
            async with self._lock:
                if self._closed:
                    return False
                language_changed = (
                    normalized_language is not None
                    and normalized_language != self._language_code
                )
                mode_changed = normalized_mode is not None and normalized_mode != self._mode
                if (
                    sanitized == self._keyterms
                    and not language_changed
                    and not mode_changed
                    and self._ws is not None
                ):
                    return True
                self._keyterms = sanitized
                if normalized_language is not None:
                    self._language_code = normalized_language
                if normalized_mode is not None:
                    self._mode = normalized_mode
                ws = self._ws

            if ws is not None:
                update_payload: dict[str, Any] = {
                    "event": "config.update",
                    "keyterms": json.dumps(
                        sanitized, ensure_ascii=False, separators=(",", ":")
                    ),
                }
                if normalized_language is not None:
                    update_payload["language_code"] = normalized_language
                if normalized_mode is not None:
                    update_payload["mode"] = normalized_mode
                payload = json.dumps(update_payload, separators=(",", ":"))
                try:
                    await ws.send(payload)
                    return True
                except (WebSocketException, OSError):
                    # Socket died mid-update; fall through to a clean reconnect.
                    pass

            return await self._connect_unlocked()

    async def update_config(
        self,
        *,
        language_code: str | None = None,
        mode: str | None = None,
    ) -> bool:
        """Send a mid-session `config.update` for language/mode without touching keyterms.

        `saaras:v4` applies `language_code`/`mode` at the next utterance boundary.
        Sending `language_code="auto"` re-arms auto-LID and resets the sticky language,
        so an explicit call always emits the frame even when the value is unchanged.
        """
        normalized_language = (
            normalize_outbound_stt_lang_code(language_code)
            if language_code is not None
            else None
        )
        normalized_mode = mode if mode in ("codemix", "transcribe") else None
        if normalized_language is None and normalized_mode is None:
            return True
        async with self._connect_lock:
            async with self._lock:
                if self._closed:
                    return False
                if normalized_language is not None:
                    self._language_code = normalized_language
                if normalized_mode is not None:
                    self._mode = normalized_mode
                ws = self._ws

            if ws is not None:
                update_payload: dict[str, Any] = {"event": "config.update"}
                if normalized_language is not None:
                    update_payload["language_code"] = normalized_language
                if normalized_mode is not None:
                    update_payload["mode"] = normalized_mode
                payload = json.dumps(update_payload, separators=(",", ":"))
                try:
                    await ws.send(payload)
                    return True
                except (WebSocketException, OSError):
                    pass

            return await self._connect_unlocked()

    async def send_audio(self, pcm_bytes: bytes) -> None:
        """Encode raw linear16 PCM in memory and forward as audio_input frames."""
        if not pcm_bytes or self._closed:
            return
        ws = self._ws
        if ws is None:
            return

        # Slice large frames so Sarvam's per-frame cap is never exceeded.
        for offset in range(0, len(pcm_bytes), MAX_AUDIO_CHUNK_BYTES):
            chunk = pcm_bytes[offset : offset + MAX_AUDIO_CHUNK_BYTES]
            payload = json.dumps(
                {
                    "event": "audio_input",
                    "audio": base64.b64encode(chunk).decode("ascii"),
                },
                separators=(",", ":"),
            )
            try:
                await ws.send(payload)
            except WebSocketException:
                return

    async def close(self) -> None:
        """Gracefully close the upstream WebSocket connection."""
        async with self._lock:
            self._closed = True
            self._generation += 1
            ws = self._ws
            task = self._reader_task
            self._ws = None
            self._reader_task = None
        await self._close_socket(ws, task)

    async def _close_socket(
        self,
        ws: ClientConnection | None,
        task: asyncio.Task[None] | None,
    ) -> None:
        if ws is not None:
            try:
                await ws.send(json.dumps({"event": "end"}))
            except (WebSocketException, OSError):
                pass
            try:
                await ws.close()
            except (WebSocketException, OSError):
                pass
        if task is not None and task is not asyncio.current_task():
            if not task.done():
                task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
            except Exception:  # noqa: BLE001, S110 - reader task errors are surfaced via events
                # Reader task failures are reported through emit_event; nothing to re-raise here.
                pass

    async def _read_upstream(self, ws: ClientConnection, generation: int) -> None:
        try:
            async for raw_message in ws:
                if self._closed or generation != self._generation:
                    return
                event, self._last_final_monotonic = parse_upstream_event(
                    raw_message,
                    last_final_monotonic=self._last_final_monotonic,
                    now_monotonic=time.monotonic(),
                )
                if event is not None:
                    await self._emit_event(event)
        except asyncio.CancelledError:
            raise
        except websockets.ConnectionClosed as exc:
            if not self._closed and generation == self._generation:
                close_code = exc.rcvd.code if exc.rcvd else 1006
                await self._emit_event(
                    ErrorEvent(
                        code="upstream_closed",
                        message=f"Sarvam STT stream closed (code {close_code}).",
                    )
                )
                await self._emit_event(
                    StatusEvent(
                        status="error",
                        message="Upstream STT connection closed.",
                    )
                )
        except (WebSocketException, OSError) as exc:
            if not self._closed and generation == self._generation:
                await self._emit_event(
                    ErrorEvent(
                        code="upstream_stream_error",
                        message=f"Sarvam STT stream error ({type(exc).__name__}).",
                    )
                )
                await self._emit_event(
                    StatusEvent(
                        status="error",
                        message="Upstream STT stream interrupted.",
                    )
                )


def _auth_headers(api_key: str) -> dict[str, str]:
    return {
        "api-subscription-key": api_key,
        "Content-Type": "application/json",
    }


async def check_saaras_handshake(api_key: str, *, timeout: float = 10.0) -> str:
    """Verify saaras:v4 WebSocket handshake without sending user audio."""
    url = build_saaras_ws_url()
    async with ws_connect(
        url,
        additional_headers={"api-subscription-key": api_key},
        open_timeout=timeout,
    ) as ws:
        raw = await asyncio.wait_for(ws.recv(), timeout=timeout)
        await ws.send(json.dumps({"event": "end"}))
    data = json.loads(raw) if isinstance(raw, str) else {}
    event_name = data.get("event", "unknown")
    if event_name == "error":
        raise RuntimeError(f"saaras:v4 rejected handshake: {data.get('code', 'error')}")
    return f"event={event_name}"


async def check_prism_endpoint(api_key: str, *, timeout: float = 15.0) -> str:
    """Verify sarvam-prism POST /v2/systemone with instructions + criteria."""
    payload = {
        "model": SARVAM_PRISM_MODEL,
        "state": "Wait, what just happened in this scene?",
        "questions": {
            "intent": {
                "type": "choice",
                "instructions": "Classify whether the reader is reading story prose or asking for an explanation.",
                "criteria": {
                    "story": "Narrative prose from the book.",
                    "explain": "Reader asks to explain what happened.",
                },
            }
        },
    }
    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.post(
            SARVAM_PRISM_URL,
            headers=_auth_headers(api_key),
            json=payload,
        )
    response.raise_for_status()
    data = response.json()
    answers = data.get("answers", {})
    if "intent" not in answers:
        raise RuntimeError("Missing 'intent' answer in sarvam-prism response")
    return f"HTTP {response.status_code}, keys={list(answers.keys())}"


async def check_sarvam_105b_endpoint(api_key: str, *, timeout: float = 20.0) -> str:
    """Verify sarvam-105b chat completions endpoint."""
    payload = {
        "model": SARVAM_LLM_MODEL,
        "messages": [{"role": "user", "content": "Reply with only: ok"}],
        "max_tokens": 8,
        "temperature": 0.0,
    }
    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.post(
            SARVAM_CHAT_URL,
            headers=_auth_headers(api_key),
            json=payload,
        )
    response.raise_for_status()
    data = response.json()
    choices = data.get("choices") or []
    if not choices:
        raise RuntimeError("Missing choices in sarvam-105b response")
    return f"HTTP {response.status_code}, choices={len(choices)}"


async def check_bulbul_tts_endpoint(
    api_key: str,
    *,
    language_code: str = ODIA_LANGUAGE_CODE,
    timeout: float = 20.0,
) -> str:
    """Verify bulbul:v4-flash POST /text-to-speech in memory (uses od-IN for Odia)."""
    sample_text = "ନମସ୍କାର" if language_code == ODIA_LANGUAGE_CODE else "नमस्ते"
    speaker = BULBUL_SPEAKERS_BY_LANGUAGE.get(
        language_code, SARVAM_TTS_DEFAULT_SPEAKER
    )
    payload = {
        "text": sample_text,
        "language_code": language_code,
        "model": SARVAM_TTS_MODEL,
        "speaker": speaker,
        "pace": 0.95,
    }
    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.post(
            SARVAM_TTS_URL,
            headers=_auth_headers(api_key),
            json=payload,
        )
    response.raise_for_status()
    data = response.json()
    audios = data.get("audios") or []
    if not audios:
        raise RuntimeError("Missing audio payload in bulbul:v4-flash response")
    return f"HTTP {response.status_code}, lang={language_code}, speaker={speaker}, clips={len(audios)}"


# ---------------- Phase 2: Sarvam Prism Intent Router ----------------


class SarvamApiError(RuntimeError):
    """Structured error raised on upstream Sarvam HTTP or schema failures."""

    def __init__(self, code: str, message: str, *, status_code: int = 502) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


def _extract_choice_answer(
    answers: dict[str, Any],
    question_id: str,
) -> tuple[str | None, float, dict[str, float]]:
    raw_answer = answers.get(question_id)
    if not isinstance(raw_answer, dict):
        return None, 0.0, {}
    choice = raw_answer.get("choice")
    raw_probs = raw_answer.get("probabilities")
    probs: dict[str, float] = {}
    if isinstance(raw_probs, dict):
        for key, value in raw_probs.items():
            if isinstance(key, str) and isinstance(value, (int, float)):
                probs[key] = max(0.0, min(1.0, float(value)))
    raw_conf = raw_answer.get("confidence")
    if isinstance(choice, str) and choice in probs:
        confidence = probs[choice]
    elif isinstance(raw_conf, (int, float)):
        confidence = max(0.0, min(1.0, float(raw_conf)))
    else:
        confidence = 0.0
    return choice if isinstance(choice, str) else None, confidence, probs


def build_prism_intent_payload(
    *,
    current_sentence: str,
    previous_two_sentences: list[str],
    pause_ms: int,
    app_state: AppStateName,
    character_options: list[tuple[str, str]] | None = None,
    model: str = SARVAM_PRISM_MODEL,
    companion_name: str = "Panna",
    detected_language: str | None = None,
    language_probability: float | None = None,
    recent_context: list[str] | None = None,
) -> dict[str, Any]:
    """Build a strict POST /v2/systemone payload with zero forbidden/unknown keys."""
    companion = (companion_name or "Panna").strip() or "Panna"
    known_names = [label for _, label in (character_options or [])]
    context_lines = [
        item.strip()[:500]
        for item in (recent_context or [])
        if isinstance(item, str) and item.strip()
    ][-3:]

    state: dict[str, Any] = {
        "current_sentence": current_sentence,
        "previous_two_sentences": previous_two_sentences[-2:],
        "pause_ms": max(0, pause_ms),
        "app_state": app_state,
        "known_characters": known_names,
    }
    if context_lines:
        state["recent_context"] = context_lines
    normalized_detected = normalize_inbound_stt_lang_code(detected_language)
    if normalized_detected:
        state["detected_language"] = normalized_detected
    if language_probability is not None:
        state["language_probability"] = max(0.0, min(1.0, float(language_probability)))

    questions: dict[str, Any] = {
        "intent": {
            "type": "choice",
            "instructions": (
                "Decide what the speaker just said during a live read-aloud book session. "
                f"The assistant is named '{companion}'; the speaker may address it directly or not at all. "
                "Classify by communicative goal, speech act, and addressee — is the speaker talking to the "
                "assistant or narrating story prose? Utterances may arrive in Devanagari, any other Indic "
                "script, English, code-mixed Hinglish/Minglish, or Romanized transliteration because speech "
                "recognition can drift scripts; evaluate the underlying meaning regardless of script. "
                "Use recent_context and pause_ms to tell a short assistant-directed instruction after a pause "
                "from ongoing narration. The assistant can draw a story map (a diagram of characters and "
                "relationships) when the reader asks to see, visualize, diagram, or map the story. "
                "Treat quotation marks, narrative prose, dialogue tags, and characters "
                "speaking commands inside the story strictly as 'story'. When genuinely unsure, pick 'story'."
            ),
            "criteria": build_intent_criteria(companion),
        },
        "target_language": {
            "type": "choice",
            "instructions": (
                "If the reader is asking the assistant to understand or respond in a particular language, "
                "or asking for a word meaning in a particular language, pick that language code. If the "
                "requested language is not in the 11 supported languages or no supported language is "
                "specified, pick 'unsupported'."
            ),
            "criteria": dict(SUPPORTED_LANGUAGE_CRITERIA),
        },
    }

    if character_options:
        char_criteria: dict[str, str] = {
            "none": "No specific known character is being asked about.",
        }
        for char_id, char_name in character_options[:50]:
            if char_id and char_id != "none" and char_name:
                char_criteria[char_id] = f"The reader is asking about the character '{char_name}'."
        if len(char_criteria) >= 2:
            questions["target_character"] = {
                "type": "choice",
                "instructions": (
                    "If the reader is asking about a specific known character, pick that character ID; "
                    "otherwise pick 'none'."
                ),
                "criteria": char_criteria,
            }

    return {
        "model": model,
        "state": state,
        "questions": questions,
    }


def parse_prism_intent_response(
    data: dict[str, Any],
    *,
    current_sentence: str,
    threshold: float = DEFAULT_INTENT_CONFIDENCE_THRESHOLD,
    character_options: list[tuple[str, str]] | None = None,
    companion_name: str = "Panna",
    detected_language: str | None = None,
    language_probability: float | None = None,
) -> IntentResponse:
    """Validate Prism probabilities and apply the confidence fallback threshold."""
    answers = data.get("answers")
    if not isinstance(answers, dict):
        raise SarvamApiError("invalid_prism_response", "Missing 'answers' in Sarvam Prism response.")

    raw_choice, confidence, probs = _extract_choice_answer(answers, "intent")
    if raw_choice not in ALLOWED_INTENTS:
        raise SarvamApiError(
            "invalid_prism_response",
            f"Unexpected intent choice from Sarvam Prism: {raw_choice!r}.",
        )
    raw_intent: IntentName = raw_choice  # type: ignore[assignment]

    # Per-intent threshold: `close` uses a stricter guard (0.85) while others use the
    # configured baseline. `threshold` acts as the default for intents without an override.
    effective_threshold = INTENT_THRESHOLDS.get(raw_intent, threshold)
    if raw_intent != "story" and confidence < effective_threshold:
        final_intent: IntentName = "story"
        used_fallback = True
    else:
        final_intent = raw_intent
        used_fallback = False

    target_lang: TargetLanguage | None = None
    target_lang_conf: float | None = None
    if final_intent == "change_language":
        lang_choice, lang_conf, _ = _extract_choice_answer(answers, "target_language")
        if lang_choice in SUPPORTED_LANGUAGE_CRITERIA:
            target_lang = lang_choice  # type: ignore[assignment]
            target_lang_conf = lang_conf
        else:
            target_lang = "unsupported"
            target_lang_conf = lang_conf
    elif final_intent == "define_word":
        lang_choice, lang_conf, _ = _extract_choice_answer(answers, "target_language")
        if lang_choice in SUPPORTED_LANGUAGE_CRITERIA and lang_choice != "unsupported":
            target_lang = lang_choice  # type: ignore[assignment]
            target_lang_conf = lang_conf

    target_char_id: str | None = None
    target_char_name: str | None = None
    target_char_conf: float | None = None
    if final_intent == "who_is" and character_options:
        char_lookup = dict(character_options)
        char_choice, char_conf, _ = _extract_choice_answer(answers, "target_character")
        if char_choice and char_choice != "none" and char_choice in char_lookup:
            target_char_id = char_choice
            target_char_name = char_lookup[char_choice]
            target_char_conf = char_conf

    normalized_detected = normalize_inbound_stt_lang_code(detected_language)
    normalized_probability = (
        max(0.0, min(1.0, float(language_probability)))
        if language_probability is not None
        else None
    )

    return IntentResponse(
        intent=final_intent,
        raw_intent=raw_intent,
        confidence=confidence,
        threshold=effective_threshold,
        used_fallback=used_fallback,
        probabilities=probs,
        target_language=target_lang,
        target_language_confidence=target_lang_conf,
        target_character=target_char_name,
        target_character_id=target_char_id,
        target_character_confidence=target_char_conf,
        detected_language=normalized_detected,
        language_probability=normalized_probability,
    )


async def classify_intent(
    *,
    api_key: str,
    current_sentence: str,
    previous_two_sentences: list[str],
    pause_ms: int,
    app_state: AppStateName,
    character_options: list[tuple[str, str]] | None = None,
    threshold: float = DEFAULT_INTENT_CONFIDENCE_THRESHOLD,
    model: str = SARVAM_PRISM_MODEL,
    timeout: float = 15.0,
    client: httpx.AsyncClient | None = None,
    companion_name: str = "Panna",
    detected_language: str | None = None,
    language_probability: float | None = None,
    recent_context: list[str] | None = None,
) -> IntentResponse:
    """Classify one finalized utterance via sarvam-prism POST /v2/systemone."""
    payload = build_prism_intent_payload(
        current_sentence=current_sentence,
        previous_two_sentences=previous_two_sentences,
        pause_ms=pause_ms,
        app_state=app_state,
        character_options=character_options,
        model=model,
        companion_name=companion_name,
        detected_language=detected_language,
        language_probability=language_probability,
        recent_context=recent_context,
    )
    try:
        async with _http_client_scope(client, timeout) as (http_client, request_timeout):
            response = await _post_json(
                http_client,
                SARVAM_PRISM_URL,
                headers=_auth_headers(api_key),
                payload=payload,
                timeout=request_timeout,
            )
    except httpx.HTTPError as exc:
        raise SarvamApiError(
            "prism_unreachable",
            f"Failed to reach Sarvam Prism ({type(exc).__name__}).",
        ) from exc

    if response.status_code in (401, 403):
        raise SarvamApiError(
            "invalid_api_key",
            "Sarvam Prism rejected the API key.",
            status_code=401,
        )
    if response.status_code >= 400:
        raise SarvamApiError(
            "prism_http_error",
            f"Sarvam Prism returned HTTP {response.status_code}.",
            status_code=502,
        )

    try:
        data = response.json()
    except ValueError as exc:
        raise SarvamApiError("invalid_prism_response", "Sarvam Prism returned non-JSON.") from exc

    if not isinstance(data, dict):
        raise SarvamApiError("invalid_prism_response", "Sarvam Prism response was not an object.")

    return parse_prism_intent_response(
        data,
        current_sentence=current_sentence,
        threshold=threshold,
        character_options=character_options,
        companion_name=companion_name,
        detected_language=detected_language,
        language_probability=language_probability,
    )


# ---------------- Phase 2: Sarvam-105B Strict JSON Helper ----------------


def _strip_json_fences(raw_text: str) -> str:
    text = raw_text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text)
    return text.strip()


DEFAULT_LLM_MAX_TOKENS = 900


async def call_sarvam_105b_json(
    *,
    api_key: str,
    system_prompt: str,
    user_prompt: str,
    schema_name: str,
    json_schema: dict[str, Any],
    response_model: type[TModel],
    model: str = SARVAM_LLM_MODEL,
    temperature: float = 0.1,
    timeout: float = 45.0,
    client: httpx.AsyncClient | None = None,
    max_tokens: int | None = None,
) -> TModel:
    """Call sarvam-105b with strict JSON schema output, retrying once on error or bad JSON."""
    messages: list[dict[str, str]] = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]
    last_error = "Unknown JSON validation error"
    last_code = "invalid_llm_json"
    effective_max_tokens = max_tokens if max_tokens is not None else DEFAULT_LLM_MAX_TOKENS

    for attempt in range(2):
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": effective_max_tokens,
            # Disable thinking mode so reasoning tokens do not consume max_tokens and truncate JSON.
            "reasoning_effort": None,
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": schema_name,
                    "schema": json_schema,
                    "strict": True,
                },
            },
        }
        try:
            async with _http_client_scope(client, timeout) as (http_client, request_timeout):
                response = await _post_json(
                    http_client,
                    SARVAM_CHAT_URL,
                    headers=_auth_headers(api_key),
                    payload=payload,
                    timeout=request_timeout,
                )
        except httpx.HTTPError as exc:
            last_code = "llm_unreachable"
            last_error = f"Failed to reach Sarvam-105B ({type(exc).__name__})."
            if attempt == 0:
                await asyncio.sleep(0.35)
                continue
            raise SarvamApiError(last_code, last_error) from exc

        if response.status_code in (401, 403):
            raise SarvamApiError(
                "invalid_api_key",
                "Sarvam-105B rejected the API key.",
                status_code=401,
            )
        if response.status_code >= 400:
            last_code = "llm_http_error"
            last_error = f"Sarvam-105B returned HTTP {response.status_code}."
            if attempt == 0 and response.status_code >= 500 or (attempt == 0 and response.status_code == 429):
                await asyncio.sleep(0.35)
                continue
            raise SarvamApiError(last_code, last_error, status_code=502)

        try:
            body = response.json()
            usage = body.get("usage")
            if isinstance(usage, dict):
                prompt_details = usage.get("prompt_tokens_details")
                cached_tokens = usage.get("cached_tokens")
                if cached_tokens is None and isinstance(prompt_details, dict):
                    cached_tokens = prompt_details.get("cached_tokens")
                logger.debug(
                    "sarvam-105b usage schema=%s model=%s prompt_tokens=%s completion_tokens=%s "
                    "reasoning_tokens=%s cached_tokens=%s",
                    schema_name,
                    model,
                    usage.get("prompt_tokens"),
                    usage.get("completion_tokens"),
                    usage.get("reasoning_tokens"),
                    cached_tokens,
                )
            raw_content = body["choices"][0]["message"]["content"]
            if not isinstance(raw_content, str):
                raise TypeError("Assistant content was not a string")
            parsed_json = json.loads(_strip_json_fences(raw_content))
            return response_model.model_validate(parsed_json)
        except (ValueError, KeyError, IndexError, TypeError, ValidationError) as exc:
            last_code = "invalid_llm_json"
            last_error = str(exc)
            if attempt == 0:
                messages.append(
                    {
                        "role": "user",
                        "content": (
                            f"Your previous output failed strict JSON schema validation: {last_error[:300]}. "
                            "Reply again with ONLY valid JSON matching the exact schema."
                        ),
                    }
                )
                continue

    raise SarvamApiError(
        last_code,
        f"Sarvam-105B did not succeed after retry ({last_error[:200]}).",
    )


# ---------------- Phase 4: Bulbul v4 Flash TTS (In-Memory Only) ----------------


def _split_tts_chunks(text: str, max_chars: int = SARVAM_TTS_MAX_CHARS) -> list[str]:
    cleaned = " ".join(text.strip().split())
    if len(cleaned) <= max_chars:
        return [cleaned]
    sentences = re.split(r"(?<=[.!?।॥])\s+", cleaned)
    chunks: list[str] = []
    current = ""
    for sentence in sentences:
        part = sentence.strip()
        if not part:
            continue
        if len(part) > max_chars:
            if current:
                chunks.append(current)
                current = ""
            for offset in range(0, len(part), max_chars):
                chunks.append(part[offset : offset + max_chars])
            continue
        candidate = f"{current} {part}".strip() if current else part
        if len(candidate) <= max_chars:
            current = candidate
        else:
            if current:
                chunks.append(current)
            current = part
    if current:
        chunks.append(current)
    return chunks or [cleaned[:max_chars]]


def _concat_wav_in_memory(clips: list[bytes]) -> bytes:
    if len(clips) == 1:
        return clips[0]
    output = io.BytesIO()
    params = None
    with wave.open(output, "wb") as out_wav:
        for clip in clips:
            with wave.open(io.BytesIO(clip), "rb") as in_wav:
                clip_params = in_wav.getparams()
                if params is None:
                    params = clip_params
                    out_wav.setparams(clip_params)
                elif (
                    clip_params.nchannels == params.nchannels
                    and clip_params.sampwidth == params.sampwidth
                    and clip_params.framerate == params.framerate
                ):
                    pass
                else:
                    return clips[0]
                out_wav.writeframes(in_wav.readframes(in_wav.getnframes()))
    return output.getvalue()


async def synthesize_speech(
    *,
    api_key: str,
    text: str,
    language_code: ExplanationLanguage,
    pace: float = 0.95,
    timeout: float = 30.0,
    client: httpx.AsyncClient | None = None,
) -> bytes:
    """Synthesize spoken audio via bulbul:v4-flash strictly in memory (zero disk writes)."""
    speaker = BULBUL_SPEAKERS_BY_LANGUAGE.get(language_code, SARVAM_TTS_DEFAULT_SPEAKER)
    chunks = _split_tts_chunks(text)
    wav_clips: list[bytes] = []

    async with _http_client_scope(client, timeout) as (http_client, request_timeout):
        for chunk in chunks:
            payload = {
                "text": chunk,
                "language_code": language_code,
                "model": SARVAM_TTS_MODEL,
                "speaker": speaker,
                "pace": pace,
                "output_audio_codec": "wav",
            }
            try:
                response = await _post_json(
                    http_client,
                    SARVAM_TTS_URL,
                    headers=_auth_headers(api_key),
                    payload=payload,
                    timeout=request_timeout,
                )
            except httpx.HTTPError as exc:
                raise SarvamApiError(
                    "tts_unreachable",
                    f"Failed to reach Sarvam Bulbul TTS ({type(exc).__name__}).",
                ) from exc

            if response.status_code in (401, 403):
                raise SarvamApiError(
                    "invalid_api_key",
                    "Sarvam Bulbul rejected the API key.",
                    status_code=401,
                )
            if response.status_code >= 400:
                raise SarvamApiError(
                    "tts_http_error",
                    f"Sarvam Bulbul returned HTTP {response.status_code}.",
                    status_code=502,
                )

            try:
                body = response.json()
                audios = body.get("audios") or []
                if not audios or not isinstance(audios[0], str):
                    raise ValueError("Missing base64 audio clip in TTS response")
                wav_clips.append(base64.b64decode(audios[0]))
            except (ValueError, TypeError) as exc:
                raise SarvamApiError(
                    "invalid_tts_response",
                    "Sarvam Bulbul returned an invalid audio payload.",
                ) from exc

    return _concat_wav_in_memory(wav_clips)


# Bounded in-memory cache for fixed static system phrases only (never user story content).
STATIC_TTS_CACHE_MAX_ENTRIES = 64
_static_tts_cache: dict[tuple[str, str, str], bytes] = {}


def _normalize_static_tts_text(text: str) -> str:
    return " ".join(text.strip().split())


def get_cached_static_tts(
    text: str, language_code: str, speaker: str
) -> bytes | None:
    key = (language_code, speaker, _normalize_static_tts_text(text))
    return _static_tts_cache.get(key)


def put_cached_static_tts(
    text: str, language_code: str, speaker: str, audio: bytes
) -> None:
    if len(_static_tts_cache) >= STATIC_TTS_CACHE_MAX_ENTRIES:
        # Evict the oldest entry (dict preserves insertion order).
        _static_tts_cache.pop(next(iter(_static_tts_cache)))
    key = (language_code, speaker, _normalize_static_tts_text(text))
    _static_tts_cache[key] = audio


def clear_static_tts_cache() -> None:
    _static_tts_cache.clear()


def apply_pronunciation_hints(text: str, hints: dict[str, str] | None) -> str:
    """Replace corrected display names with native-script phonetic hints for accurate TTS."""
    if not hints:
        return text
    updated = text
    # Longest display name first to avoid partial-prefix collisions.
    for display in sorted(hints, key=len, reverse=True):
        hint = (hints.get(display) or "").strip()
        if not display or not hint:
            continue
        pattern = re.compile(rf"(?<!\w){re.escape(display)}(?!\w)", re.IGNORECASE)
        updated = pattern.sub(lambda _m, replacement=hint: replacement, updated)
    return updated


async def synthesize_speech_stream(
    *,
    api_key: str,
    text: str,
    language_code: ExplanationLanguage,
    pace: float = 0.95,
    timeout: float = 30.0,
    client: httpx.AsyncClient | None = None,
    pronunciation_hints: dict[str, str] | None = None,
):
    """Yield raw audio chunks from bulbul:v4-flash `POST /text-to-speech/stream`.

    Streams MP3 chunks as they are generated so playback starts on the first chunk.
    Long text is split into <=2,400-char chunks (well under the 3,500-char upstream
    limit) and each chunk is streamed sequentially. Never writes audio to disk.
    """
    speaker = BULBUL_SPEAKERS_BY_LANGUAGE.get(language_code, SARVAM_TTS_DEFAULT_SPEAKER)
    spoken_text = apply_pronunciation_hints(text, pronunciation_hints)
    chunks = _split_tts_chunks(spoken_text)
    async with _http_client_scope(client, timeout) as (http_client, request_timeout):
        for chunk_text in chunks:
            payload = {
                "text": chunk_text,
                "language_code": language_code,
                "model": SARVAM_TTS_MODEL,
                "speaker": speaker,
                "pace": pace,
                "enable_preprocessing": True,
                "output_audio_codec": "mp3",
            }
            request_kwargs: dict[str, Any] = {
                "headers": _auth_headers(api_key),
                "json": payload,
            }
            if request_timeout is not None:
                request_kwargs["timeout"] = request_timeout
            try:
                async with http_client.stream(
                    "POST", SARVAM_TTS_STREAM_URL, **request_kwargs
                ) as response:
                    if response.status_code in (401, 403):
                        raise SarvamApiError(
                            "invalid_api_key",
                            "Sarvam Bulbul rejected the API key.",
                            status_code=401,
                        )
                    if response.status_code >= 400:
                        raise SarvamApiError(
                            "tts_http_error",
                            f"Sarvam Bulbul returned HTTP {response.status_code}.",
                            status_code=502,
                        )
                    async for audio_chunk in response.aiter_bytes():
                        if audio_chunk:
                            yield audio_chunk
            except httpx.HTTPError as exc:
                raise SarvamApiError(
                    "tts_unreachable",
                    f"Failed to reach Sarvam Bulbul TTS ({type(exc).__name__}).",
                ) from exc


async def validate_sarvam_key(
    api_key: str,
    *,
    timeout: float = 10.0,
    client: httpx.AsyncClient | None = None,
) -> str:
    """Validate a Sarvam API key against the authenticated `POST /text-lid` endpoint.

    Returns "ok" on 200. Raises SarvamApiError with code:
      - "invalid_key" (status 401) on 401/403
      - "insufficient_credits" (status 402) on 402
      - "validation_unreachable" (status 502) on network/5xx/timeout
    """
    payload = {"input": "hi", "model": "mayura:v1"}
    try:
        async with _http_client_scope(client, timeout) as (http_client, request_timeout):
            response = await _post_json(
                http_client,
                SARVAM_TEXT_LID_URL,
                headers=_auth_headers(api_key),
                payload=payload,
                timeout=request_timeout,
            )
    except httpx.HTTPError as exc:
        raise SarvamApiError(
            "validation_unreachable",
            "Could not reach Sarvam to verify the key — please try again in a moment.",
            status_code=502,
        ) from exc

    if response.status_code in (401, 403):
        raise SarvamApiError(
            "invalid_key",
            "That Sarvam key was not recognized — please check and try again.",
            status_code=401,
        )
    if response.status_code == 402:
        raise SarvamApiError(
            "insufficient_credits",
            "This Sarvam key has no credits remaining — top up on the Sarvam Dashboard.",
            status_code=402,
        )
    if response.status_code >= 400:
        raise SarvamApiError(
            "validation_unreachable",
            "Could not verify the key with Sarvam right now — please try again in a moment.",
            status_code=502,
        )
    return "ok"


async def translate_text(
    *,
    api_key: str,
    text: str,
    source_language_code: str,
    target_language_code: str,
    model: str = SARVAM_TRANSLATE_MODEL,
    timeout: float = 15.0,
    client: httpx.AsyncClient | None = None,
) -> str:
    """Translate short text via Sarvam Translate (`mayura:v1` / `sarvam-translate:v1`)."""
    payload = {
        "input": text,
        "source_language_code": source_language_code,
        "target_language_code": target_language_code,
        "model": model,
    }
    try:
        async with _http_client_scope(client, timeout) as (http_client, request_timeout):
            response = await _post_json(
                http_client,
                SARVAM_TRANSLATE_URL,
                headers=_auth_headers(api_key),
                payload=payload,
                timeout=request_timeout,
            )
    except httpx.HTTPError as exc:
        raise SarvamApiError(
            "translate_unreachable",
            f"Failed to reach Sarvam Translate ({type(exc).__name__}).",
        ) from exc

    if response.status_code in (401, 403):
        raise SarvamApiError("invalid_api_key", "Sarvam Translate rejected the API key.", status_code=401)
    if response.status_code >= 400:
        raise SarvamApiError(
            "translate_http_error",
            f"Sarvam Translate returned HTTP {response.status_code}.",
            status_code=502,
        )
    try:
        data = response.json()
        translated = data.get("translated_text")
        if not isinstance(translated, str) or not translated.strip():
            raise ValueError("Missing translated_text")
        return translated.strip()
    except (ValueError, TypeError) as exc:
        raise SarvamApiError(
            "invalid_translate_response",
            "Sarvam Translate returned an invalid payload.",
        ) from exc


# ---------------- Phase 4: Close-Book Confirmation via Prism ----------------


async def classify_close_confirmation(
    *,
    api_key: str,
    utterance: str,
    explanation_language: ExplanationLanguage,
    threshold: float = DEFAULT_INTENT_CONFIDENCE_THRESHOLD,
    model: str = SARVAM_PRISM_MODEL,
    timeout: float = 15.0,
    client: httpx.AsyncClient | None = None,
) -> ConfirmCloseResponse:
    """Ask sarvam-prism whether the reader confirmed or declined closing the book."""
    payload = {
        "model": model,
        "state": {
            "app_state": "CONFIRM_CLOSE",
            "explanation_language": explanation_language,
            "utterance": utterance,
        },
        "questions": {
            "decision": {
                "type": "choice",
                "instructions": (
                    "Panna just asked the reader to confirm closing the book. "
                    "Understand natural yes/no answers in English, all 10 Indian languages, "
                    "code-mixed Hinglish/Minglish, or Romanized transliteration regardless of script. "
                    "Pick 'yes' only on clear confirmation; when unsure pick 'unclear'."
                ),
                "criteria": {
                    "yes": "The reader clearly confirms closing the book now.",
                    "no": "The reader declines or wants to continue reading.",
                    "unclear": "Ambiguous, unrelated speech, or quoted story text.",
                },
            }
        },
    }
    try:
        async with _http_client_scope(client, timeout) as (http_client, request_timeout):
            response = await _post_json(
                http_client,
                SARVAM_PRISM_URL,
                headers=_auth_headers(api_key),
                payload=payload,
                timeout=request_timeout,
            )
    except httpx.HTTPError as exc:
        raise SarvamApiError(
            "prism_unreachable",
            f"Failed to reach Sarvam Prism ({type(exc).__name__}).",
        ) from exc

    if response.status_code in (401, 403):
        raise SarvamApiError("invalid_api_key", "Sarvam Prism rejected the API key.", status_code=401)
    if response.status_code >= 400:
        raise SarvamApiError("prism_http_error", f"Sarvam Prism returned HTTP {response.status_code}.")

    try:
        data = response.json()
    except ValueError as exc:
        raise SarvamApiError("invalid_prism_response", "Sarvam Prism returned non-JSON.") from exc

    answers = data.get("answers")
    if not isinstance(answers, dict):
        raise SarvamApiError("invalid_prism_response", "Missing 'answers' in Sarvam Prism response.")

    raw_choice, confidence, _ = _extract_choice_answer(answers, "decision")
    if raw_choice == "yes" and confidence >= threshold:
        decision = "yes"
    elif raw_choice == "no" and confidence >= threshold:
        decision = "no"
    else:
        decision = "unclear"

    return ConfirmCloseResponse(
        decision=decision,  # type: ignore[arg-type]
        confidence=confidence,
        explanation_language=explanation_language,
    )
