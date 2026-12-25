"""Sarvam AI settings, endpoint constants, and saaras:v4 realtime WS proxy."""

from __future__ import annotations

import asyncio
import base64
import io
import json
import os
import re
import time
import wave
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TypeVar
from urllib.parse import urlencode

import httpx
import websockets
from dotenv import load_dotenv
from pydantic import BaseModel, ValidationError
from websockets.asyncio.client import ClientConnection, connect as ws_connect
from websockets.exceptions import InvalidStatus, WebSocketException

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

TModel = TypeVar("TModel", bound=BaseModel)

BACKEND_DIR = Path(__file__).resolve().parent
ENV_FILE = BACKEND_DIR / ".env"

# Official Sarvam endpoints and models (Odia TTS/Prism code is od-IN, never or-IN).
SARVAM_STT_WS_URL = "wss://api.sarvam.ai/speech-to-text-realtime/ws"
SARVAM_STT_MODEL = "saaras:v4"
SARVAM_PRISM_URL = "https://api.sarvam.ai/v2/systemone"
SARVAM_PRISM_MODEL = "sarvam-prism"
SARVAM_CHAT_URL = "https://api.sarvam.ai/v1/chat/completions"
SARVAM_LLM_MODEL = "sarvam-105b"
SARVAM_TTS_URL = "https://api.sarvam.ai/text-to-speech"
SARVAM_TTS_MODEL = "bulbul:v4-flash"
SARVAM_TTS_DEFAULT_SPEAKER = "shubh_enhi_ads"
SARVAM_TTS_MAX_CHARS = 2400
ODIA_LANGUAGE_CODE = "od-IN"

# Verified persona speaker IDs from sarvamai==0.1.52 TextToSpeechClient.convert.
BULBUL_SPEAKERS_BY_LANGUAGE: dict[ExplanationLanguage, str] = {
    "hi-IN": "roopa_hi_narration",
    "bn-IN": "roopa_bn_conversational",
    "gu-IN": "pooja_gu_conversational",
    "kn-IN": "chaitra_kn_narration",
    "ml-IN": "roopa",
    "mr-IN": "mrunal_mr_narration",
    "od-IN": "roopa",
    "pa-IN": "harpreet_pa_narration",
    "ta-IN": "gokul_ta_narration",
    "te-IN": "kavitha_te_narration",
    "en-IN": "aditi_en_stories",
}

PLACEHOLDER_KEYS = {"", "your_sarvam_api_key_here", "replace_me"}
DEFAULT_CORS_ORIGINS = ["http://localhost:5173", "http://127.0.0.1:5173"]
DEFAULT_SLEEP_TIMEOUT_SECONDS = 120
DEFAULT_INTENT_CONFIDENCE_THRESHOLD = 0.7
DEFAULT_RATE_LIMIT_LLM_PER_IP = 60
DEFAULT_RATE_LIMIT_LLM_GLOBAL = 300
DEFAULT_RATE_LIMIT_TTS_PER_IP = 20
DEFAULT_RATE_LIMIT_TTS_GLOBAL = 100
DEFAULT_RATE_LIMIT_PARAGRAPH_PER_IP = 120
STT_SAMPLE_RATE = 16000
STT_ENCODING = "linear16"
STT_LANGUAGE_CODE = "auto"
STT_MODE = "codemix"
MAX_AUDIO_CHUNK_BYTES = 16_000

ServerEvent = TranscriptEvent | StatusEvent | ErrorEvent
EventCallback = Callable[[ServerEvent], Awaitable[None]]

PANNA_HINT_PATTERN = re.compile(r"(?<!\w)(panna|पन्ना)(?!\w)", re.IGNORECASE)

ALLOWED_INTENTS: tuple[IntentName, ...] = (
    "story",
    "explain",
    "change_language",
    "who_is",
    "fix_name",
    "pause",
    "resume",
    "close",
)

SUPPORTED_LANGUAGE_CRITERIA: dict[TargetLanguage, str] = {
    "hi-IN": "Reader explicitly asks to explain in Hindi (हिन्दी / Hindi mein).",
    "bn-IN": "Reader explicitly asks to explain in Bengali / Bangla (বাংলা).",
    "gu-IN": "Reader explicitly asks to explain in Gujarati (ગુજરાતી).",
    "kn-IN": "Reader explicitly asks to explain in Kannada (ಕನ್ನಡ).",
    "ml-IN": "Reader explicitly asks to explain in Malayalam (മലയാളം).",
    "mr-IN": "Reader explicitly asks to explain in Marathi (मराठी).",
    "od-IN": "Reader explicitly asks to explain in Odia / Oriya (ଓଡ଼ିଆ).",
    "pa-IN": "Reader explicitly asks to explain in Punjabi (ਪੰਜਾਬੀ).",
    "ta-IN": "Reader explicitly asks to explain in Tamil (தமிழ்).",
    "te-IN": "Reader explicitly asks to explain in Telugu (తెలుగు).",
    "en-IN": "Reader explicitly asks to explain in English.",
    "unsupported": (
        "Reader explicitly asks for a language NOT in the 11 supported languages "
        "(e.g. French, Spanish, German, Japanese), or no specific supported language is named."
    ),
}

INTENT_CRITERIA: dict[IntentName, str] = {
    "story": (
        "Default option. Book prose, narration, or QUOTED CHARACTER DIALOGUE read aloud from the story — "
        "EVEN when a character says commands like 'Explain yourself!', 'Explain in English,' she whispered, "
        "'Wait a minute, who is this?', 'Stop!', 'Ruko', or 'Bas aaj ke liye itna,' kaha dadaji ne. "
        "Any quoted speech, dialogue tag (said, asked, whispered, kaha, mhanala, म्हणाली), or unsure input belongs here."
    ),
    "explain": (
        "The READER themselves (not a character in the book) asks what just happened, asks for a summary, "
        "recap, or explanation of the scene in English, Hindi, Marathi, Hinglish, or another Indian language "
        "(e.g. 'Wait, what just happened?', 'Kya hua abhi?', 'Samaaj nahi aaya', 'Ek baar samjhao', 'काय झालं?')."
    ),
    "change_language": (
        "The READER themselves explicitly asks to switch the explanation language "
        "(e.g. 'Tamil mein batao', 'Explain in Marathi', 'Switch to Bengali', 'French mein samjhao'). "
        "NEVER select this for dialogue inside quotation marks or characters talking about languages."
    ),
    "who_is": (
        "The READER themselves asks who a specific character is "
        "(e.g. 'Yeh Ravi kaun hai?', 'Who is Meera?', 'Ha Mahesh kon ahe?', 'हा कोण आहे?'). "
        "NEVER select this for a character inside the story asking who someone is."
    ),
    "fix_name": (
        "The READER themselves corrects a misspelled or misheard character name "
        "(e.g. 'It is Raavi, not Ravi', 'Ravi nahi Raavi hai', 'Tyacha naav Suresh ahe, Ramesh nahi'). "
        "NEVER select this for dialogue where a character lies about or states their own name."
    ),
    "pause": (
        "The READER themselves asks to pause reading/listening briefly "
        "(e.g. 'Ek minute', 'Hold on, pause', 'Thamba ek minute', 'Pause reading'). "
        "NEVER select this for character dialogue like 'Stop!' or 'Ruko!'."
    ),
    "resume": (
        "The READER themselves asks to continue or resume reading after a pause or interruption "
        "(e.g. 'Chalo, aage padhte hain', 'Let's continue reading', 'Chala pudhe vachuya'). "
        "Especially relevant when app_state is PAUSED."
    ),
    "close": (
        "The READER themselves clearly asks to stop/close the book session for today "
        "(e.g. 'Bas, aaj ke liye itna', 'Close the book', 'Aaj itkacha bas', 'Done reading for today'). "
        "In CONFIRM_CLOSE state, a clear confirmation like 'yes, close it' also maps here. "
        "NEVER select this for dialogue tags or characters ending a conversation inside the story."
    ),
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
    rate_limit_llm_per_ip: int = DEFAULT_RATE_LIMIT_LLM_PER_IP
    rate_limit_llm_global: int = DEFAULT_RATE_LIMIT_LLM_GLOBAL
    rate_limit_tts_per_ip: int = DEFAULT_RATE_LIMIT_TTS_PER_IP
    rate_limit_tts_global: int = DEFAULT_RATE_LIMIT_TTS_GLOBAL
    rate_limit_paragraph_per_ip: int = DEFAULT_RATE_LIMIT_PARAGRAPH_PER_IP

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


def load_settings() -> BackendSettings:
    """Load environment configuration without logging or exposing secrets."""
    env_exists = ENV_FILE.is_file()
    if env_exists:
        load_dotenv(ENV_FILE, override=False)

    raw_key = os.getenv("SARVAM_API_KEY", "").strip()
    api_key = None if raw_key.lower() in PLACEHOLDER_KEYS else raw_key

    configured_model = os.getenv("SARVAM_STT_MODEL", SARVAM_STT_MODEL).strip()
    stt_model = configured_model or SARVAM_STT_MODEL
    prism_model = os.getenv("SARVAM_PRISM_MODEL", SARVAM_PRISM_MODEL).strip() or SARVAM_PRISM_MODEL
    llm_model = os.getenv("SARVAM_LLM_MODEL", SARVAM_LLM_MODEL).strip() or SARVAM_LLM_MODEL

    return BackendSettings(
        sarvam_api_key=api_key,
        sarvam_stt_model=stt_model,
        sarvam_prism_model=prism_model,
        sarvam_llm_model=llm_model,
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
    )


def build_saaras_ws_url(
    keyterms: Iterable[str] | None = None,
    *,
    model: str = SARVAM_STT_MODEL,
) -> str:
    """Build the Sarvam saaras:v4 realtime STT WebSocket URL with optional keyterms."""
    params: dict[str, str] = {
        "model": model,
        "language_code": STT_LANGUAGE_CODE,
        "mode": STT_MODE,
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
        return (
            TranscriptEvent(
                type="partial",
                text=text,
                pause_ms=0,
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
        return (
            TranscriptEvent(
                type="final",
                text=cleaned_text,
                pause_ms=pause_ms,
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
    ) -> None:
        self._api_key = api_key
        self._emit_event = emit_event
        self._model = model
        self._keyterms: list[str] = sanitize_keyterms(keyterms or [])
        self._ws: ClientConnection | None = None
        self._reader_task: asyncio.Task[None] | None = None
        self._last_final_monotonic: float | None = None
        self._generation = 0
        self._closed = False
        self._lock = asyncio.Lock()

    async def connect(self) -> bool:
        """Open (or reopen) the upstream Sarvam WebSocket connection."""
        async with self._lock:
            if self._closed:
                return False
            self._generation += 1
            generation = self._generation
            previous_ws = self._ws
            previous_task = self._reader_task
            self._ws = None
            self._reader_task = None

        await self._close_socket(previous_ws, previous_task)

        url = build_saaras_ws_url(self._keyterms, model=self._model)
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

        async with self._lock:
            if self._closed or generation != self._generation:
                await self._close_socket(upstream, None)
                return False
            self._ws = upstream
            self._reader_task = asyncio.create_task(
                self._read_upstream(upstream, generation),
                name=f"saaras-reader-{generation}",
            )
        return True

    async def update_keyterms(self, keyterms: Iterable[str]) -> bool:
        """Cleanly reconnect upstream with updated keyterms without dropping client WS."""
        sanitized = sanitize_keyterms(keyterms)
        if sanitized == self._keyterms and self._ws is not None:
            return True
        self._keyterms = sanitized
        await self._emit_event(
            StatusEvent(
                status="reconnecting",
                message="Updating recognition keyterms.",
            )
        )
        return await self.connect()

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
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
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
    payload = {
        "text": sample_text,
        "language_code": language_code,
        "model": SARVAM_TTS_MODEL,
        "speaker": SARVAM_TTS_DEFAULT_SPEAKER,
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
    return f"HTTP {response.status_code}, lang={language_code}, clips={len(audios)}"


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
) -> dict[str, Any]:
    """Build a strict POST /v2/systemone payload with zero forbidden/unknown keys."""
    panna_mentioned = bool(PANNA_HINT_PATTERN.search(current_sentence))
    known_names = [label for _, label in (character_options or [])]

    state: dict[str, Any] = {
        "current_sentence": current_sentence,
        "previous_two_sentences": previous_two_sentences[-2:],
        "pause_ms": max(0, pause_ms),
        "app_state": app_state,
        "panna_mentioned": panna_mentioned,
        "known_characters": known_names,
    }

    questions: dict[str, Any] = {
        "intent": {
            "type": "choice",
            "instructions": (
                "Decide what the reader just said during a live read-aloud book session. "
                "Saying 'Panna' is an optional contextual hint that the reader is addressing the app, "
                "never required. Understand natural phrasing in English, all 10 Indian languages "
                "(Hindi, Bengali, Gujarati, Kannada, Malayalam, Marathi, Odia, Punjabi, Tamil, Telugu), "
                "and Hinglish. Treat quotation marks, narrative prose, or characters speaking commands "
                "inside the story strictly as 'story'. When unsure, pick 'story'."
            ),
            "criteria": dict(INTENT_CRITERIA),
        },
        "target_language": {
            "type": "choice",
            "instructions": (
                "If the reader explicitly asks to change the explanation language, pick the requested "
                "language code. If the requested language is not in the 11 supported languages or no "
                "supported language is specified, pick 'unsupported'."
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
                    "If the reader is asking 'who is this character?', pick the referenced character ID; "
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

    if raw_intent != "story" and confidence < threshold:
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

    return IntentResponse(
        intent=final_intent,
        raw_intent=raw_intent,
        confidence=confidence,
        threshold=threshold,
        used_fallback=used_fallback,
        probabilities=probs,
        target_language=target_lang,
        target_language_confidence=target_lang_conf,
        target_character=target_char_name,
        target_character_id=target_char_id,
        target_character_confidence=target_char_conf,
        panna_mentioned=bool(PANNA_HINT_PATTERN.search(current_sentence)),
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
) -> IntentResponse:
    """Classify one finalized utterance via sarvam-prism POST /v2/systemone."""
    payload = build_prism_intent_payload(
        current_sentence=current_sentence,
        previous_two_sentences=previous_two_sentences,
        pause_ms=pause_ms,
        app_state=app_state,
        character_options=character_options,
        model=model,
    )
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.post(
                SARVAM_PRISM_URL,
                headers=_auth_headers(api_key),
                json=payload,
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
    )


# ---------------- Phase 2: Sarvam-105B Strict JSON Helper ----------------


def _strip_json_fences(raw_text: str) -> str:
    text = raw_text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text)
    return text.strip()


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
) -> TModel:
    """Call sarvam-105b with strict JSON schema output, retrying once on error or bad JSON."""
    messages: list[dict[str, str]] = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]
    last_error = "Unknown JSON validation error"
    last_code = "invalid_llm_json"

    for attempt in range(2):
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": 1800,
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
            async with httpx.AsyncClient(timeout=timeout) as client:
                response = await client.post(
                    SARVAM_CHAT_URL,
                    headers=_auth_headers(api_key),
                    json=payload,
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
            raw_content = body["choices"][0]["message"]["content"]
            if not isinstance(raw_content, str):
                raise ValueError("Assistant content was not a string")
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
) -> bytes:
    """Synthesize spoken audio via bulbul:v4-flash strictly in memory (zero disk writes)."""
    speaker = BULBUL_SPEAKERS_BY_LANGUAGE.get(language_code, SARVAM_TTS_DEFAULT_SPEAKER)
    chunks = _split_tts_chunks(text)
    wav_clips: list[bytes] = []

    async with httpx.AsyncClient(timeout=timeout) as client:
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
                response = await client.post(
                    SARVAM_TTS_URL,
                    headers=_auth_headers(api_key),
                    json=payload,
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


# ---------------- Phase 4: Close-Book Confirmation via Prism ----------------


async def classify_close_confirmation(
    *,
    api_key: str,
    utterance: str,
    explanation_language: ExplanationLanguage,
    threshold: float = DEFAULT_INTENT_CONFIDENCE_THRESHOLD,
    model: str = SARVAM_PRISM_MODEL,
    timeout: float = 15.0,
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
                    "Understand natural yes/no answers in English, Hindi, Marathi, Hinglish, "
                    "or any of the 10 Indian languages. Pick 'yes' only on clear confirmation; "
                    "when unsure pick 'unclear'."
                ),
                "criteria": {
                    "yes": "Clear confirmation to close the book now (e.g. 'yes', 'haan band karo', 'ho band kara', 'done').",
                    "no": "Reader declines or wants to continue reading (e.g. 'no', 'nahi abhi nahi', 'keep reading', 'chalu theva').",
                    "unclear": "Ambiguous, unrelated speech, or quoted story text.",
                },
            }
        },
    }
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.post(
                SARVAM_PRISM_URL,
                headers=_auth_headers(api_key),
                json=payload,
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
