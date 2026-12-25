"""Panna Phase 3 FastAPI server: saaras:v4 STT WS, Prism intent, Sarvam-105B story map & SPA serving."""

from __future__ import annotations

import asyncio
import json
import math
import os
import re
import time
from collections import deque
from pathlib import Path
from typing import Any, TypeVar
from urllib.parse import urlsplit

from fastapi import FastAPI, Header, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ValidationError

from sarvam_client import (
    SARVAM_STT_MODEL,
    SaarasRealtimeProxy,
    SarvamApiError,
    ServerEvent,
    call_sarvam_105b_json,
    classify_close_confirmation,
    classify_intent,
    load_settings,
    synthesize_speech,
)
from schemas import (
    ConfirmCloseRequest,
    ConfirmCloseResponse,
    ErrorEvent,
    HealthResponse,
    InitControl,
    IntentRequest,
    IntentResponse,
    KeytermsControl,
    PingControl,
    RecallFeedbackRequest,
    RecallFeedbackResponse,
    RecallStartRequest,
    RecallStartResponse,
    StatusEvent,
    StoryExplainRequest,
    StoryExplainResponse,
    StoryFixNameRequest,
    StoryFixNameResponse,
    StoryLanguageRequest,
    StoryLanguageResponse,
    StoryParagraphRequest,
    StoryResetRequest,
    StoryStateResponse,
    StoryWhoIsRequest,
    StoryWhoIsResponse,
    TtsRequest,
    sanitize_keyterms,
    utc_now_iso,
)
from story_engine import (
    SUPPORTED_LANGUAGE_LABELS,
    SessionLimitExceededError,
    StoryEngine,
)

TModel = TypeVar("TModel", bound=BaseModel)

MAX_WS_BINARY_FRAME_BYTES = 65_536
MAX_WS_TEXT_FRAME_BYTES = 8_192
MAX_WS_PER_IP = 3
MAX_WS_GLOBAL = 20
MAX_WS_SESSION_SECONDS = 3600
WS_INIT_TIMEOUT_SECONDS = 5.0
KEYTERMS_UPDATE_COOLDOWN_SECONDS = 2.0
RATE_LIMIT_WINDOW_SECONDS = 60.0
MAX_RATE_LIMIT_BUCKETS = 2048
GLOBAL_BUCKET_KEY = "__global__"
SESSION_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{16,128}$")
DEFAULT_FRONTEND_DIST = Path(__file__).resolve().parent.parent / "frontend" / "dist"
FRONTEND_DIST_DIR = Path(os.getenv("FRONTEND_DIST_DIR", str(DEFAULT_FRONTEND_DIST))).resolve()


class _SlidingWindowLimiter:
    """Bounded in-memory sliding-window rate limiter (zero external dependencies)."""

    def __init__(
        self,
        *,
        window_seconds: float = RATE_LIMIT_WINDOW_SECONDS,
        max_buckets: int = MAX_RATE_LIMIT_BUCKETS,
    ) -> None:
        self._window_seconds = window_seconds
        self._max_buckets = max_buckets
        self._buckets: dict[str, deque[float]] = {}
        self._ops = 0

    def reset(self) -> None:
        self._buckets.clear()
        self._ops = 0

    def _prune_bucket(self, bucket: deque[float], cutoff: float) -> None:
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()

    def _cleanup_stale(self, now: float) -> None:
        cutoff = now - self._window_seconds
        for key in list(self._buckets.keys()):
            bucket = self._buckets[key]
            self._prune_bucket(bucket, cutoff)
            if not bucket:
                self._buckets.pop(key, None)

    def _ensure_bucket_capacity(self) -> None:
        if len(self._buckets) < self._max_buckets:
            return
        # Evict oldest non-global bucket by most recent timestamp so memory stays bounded.
        candidates = (
            (key, bucket[-1] if bucket else 0.0)
            for key, bucket in self._buckets.items()
            if not key.endswith(f":{GLOBAL_BUCKET_KEY}")
        )
        evict_key = min(candidates, key=lambda item: item[1], default=(None, 0.0))[0]
        if evict_key is not None:
            self._buckets.pop(evict_key, None)

    def check_and_record(
        self,
        scope: str,
        client_ip: str,
        *,
        per_ip_limit: int,
        global_limit: int | None = None,
    ) -> tuple[bool, int]:
        """Return (allowed, retry_after_seconds) atomically for per-IP and global limits."""
        now = time.monotonic()
        cutoff = now - self._window_seconds
        self._ops += 1
        if self._ops % 128 == 0:
            self._cleanup_stale(now)

        ip_key = f"{scope}:{client_ip}"
        ip_bucket = self._buckets.get(ip_key)
        if ip_bucket is not None:
            self._prune_bucket(ip_bucket, cutoff)
            if len(ip_bucket) >= per_ip_limit:
                retry_after = max(1, math.ceil(self._window_seconds - (now - ip_bucket[0])))
                return False, retry_after

        global_key = f"{scope}:{GLOBAL_BUCKET_KEY}"
        global_bucket = self._buckets.get(global_key) if global_limit is not None else None
        if global_bucket is not None and global_limit is not None:
            self._prune_bucket(global_bucket, cutoff)
            if len(global_bucket) >= global_limit:
                retry_after = max(1, math.ceil(self._window_seconds - (now - global_bucket[0])))
                return False, retry_after

        if ip_bucket is None:
            self._ensure_bucket_capacity()
            ip_bucket = deque()
            self._buckets[ip_key] = ip_bucket
        ip_bucket.append(now)

        if global_limit is not None:
            if global_bucket is None:
                global_bucket = deque()
                self._buckets[global_key] = global_bucket
            global_bucket.append(now)

        return True, 0


settings = load_settings()
story_engine = StoryEngine()
rate_limiter = _SlidingWindowLimiter()
active_stt_proxies: dict[str, set[SaarasRealtimeProxy]] = {}
_ws_connections_global = 0
_ws_connections_by_ip: dict[str, int] = {}

CONTENT_SECURITY_POLICY = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self' https://fonts.googleapis.com; "
    "font-src 'self' https://fonts.gstatic.com; "
    "connect-src 'self' ws: wss:; "
    "img-src 'self' data:; "
    "media-src 'self' blob:; "
    "frame-ancestors 'none'; "
    "base-uri 'self'; "
    "form-action 'self'"
)

app = FastAPI(title="Panna Backend (Phase 4)", version="0.4.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)


@app.middleware("http")
async def add_security_headers(request: Request, call_next: Any) -> Response:
    """Apply defense-in-depth HTTP security headers compatible with Fonts, AudioWorklet, and WS."""
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Permissions-Policy"] = "microphone=(self), camera=(), geolocation=()"
    response.headers["Content-Security-Policy"] = CONTENT_SECURITY_POLICY
    return response


def _get_client_ip(request_or_ws: Request | WebSocket) -> str:
    """Return client IP populated by uvicorn strictly from trusted proxy IPs."""
    client = request_or_ws.client
    if client is not None and client.host:
        return client.host
    return "unknown"


def _enforce_rate_limit(
    request: Request,
    scope: str,
    *,
    per_ip_limit: int,
    global_limit: int | None = None,
) -> None:
    allowed, retry_after = rate_limiter.check_and_record(
        scope,
        _get_client_ip(request),
        per_ip_limit=per_ip_limit,
        global_limit=global_limit,
    )
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail={
                "code": "rate_limited",
                "message": "Too many requests. Please pause briefly.",
            },
            headers={"Retry-After": str(retry_after)},
        )


def _is_ws_origin_allowed(websocket: WebSocket, cors_origins: list[str]) -> bool:
    """Validate WebSocket Origin against cors_origins or same-origin Host header."""
    raw_origin = websocket.headers.get("origin")
    if not raw_origin:
        # Non-browser clients (CLI smoke tests) do not send an Origin header.
        return True
    origin = raw_origin.strip().rstrip("/")
    if not origin or origin.lower() == "null":
        return False

    parsed = urlsplit(origin)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return False
    if parsed.path or parsed.query or parsed.fragment:
        return False

    normalized_origin = f"{parsed.scheme.lower()}://{parsed.netloc.lower()}"
    allowed_origins = {item.strip().rstrip("/").lower() for item in cors_origins if item.strip()}
    if normalized_origin in allowed_origins:
        return True

    raw_host = websocket.headers.get("host", "").strip().lower()
    if raw_host and parsed.netloc.lower() == raw_host:
        return True

    return False


def _require_session_id(raw: str | None) -> str:
    """Strictly validate session_id; never fall back to a shared default session."""
    if not raw:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "invalid_session_id",
                "message": "A valid session_id (16-128 URL-safe characters) is required.",
            },
        )
    cleaned = raw.strip()
    if not cleaned or not SESSION_ID_PATTERN.fullmatch(cleaned):
        raise HTTPException(
            status_code=422,
            detail={
                "code": "invalid_session_id",
                "message": "A valid session_id (16-128 URL-safe characters) is required.",
            },
        )
    return cleaned


def _require_api_key() -> tuple[str, Any]:
    current = load_settings()
    if not current.has_api_key or current.sarvam_api_key is None:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "missing_api_key",
                "message": "SARVAM_API_KEY is not configured in backend/.env.",
            },
        )
    return current.sarvam_api_key, current


def _make_llm_caller(api_key: str, model: str):
    async def _caller(
        system_prompt: str,
        user_prompt: str,
        schema_name: str,
        json_schema: dict[str, Any],
        response_model: type[TModel],
    ) -> TModel:
        return await call_sarvam_105b_json(
            api_key=api_key,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            schema_name=schema_name,
            json_schema=json_schema,
            response_model=response_model,
            model=model,
        )

    return _caller


async def _push_keyterms_to_session(session_id: str, keyterms: list[str]) -> bool:
    proxies = list(active_stt_proxies.get(session_id, ()))
    if not proxies:
        return False
    pushed_any = False
    for proxy in proxies:
        if await proxy.update_keyterms(keyterms):
            pushed_any = True
    return pushed_any


async def _send_event(websocket: WebSocket, event: ServerEvent) -> None:
    try:
        await websocket.send_json(event.model_dump(exclude_none=True))
    except (RuntimeError, WebSocketDisconnect):
        pass


@app.get("/api/health", response_model=HealthResponse)
async def get_health() -> HealthResponse:
    """Return service health and API-key presence without exposing the key."""
    current = load_settings()
    return HealthResponse(
        status="ok",
        has_api_key=current.has_api_key,
        sarvam_stt_model=SARVAM_STT_MODEL,
        phase=4,
    )


@app.post("/api/intent", response_model=IntentResponse)
async def post_intent(http_request: Request, request: IntentRequest) -> IntentResponse:
    """Classify one finalized utterance via sarvam-prism with 0.7 threshold fallback."""
    current = load_settings()
    _enforce_rate_limit(
        http_request,
        "llm",
        per_ip_limit=current.rate_limit_llm_per_ip,
        global_limit=current.rate_limit_llm_global,
    )
    api_key, current = _require_api_key()
    session_id = _require_session_id(request.session_id)
    session = story_engine.peek_session(session_id)

    if request.known_characters is not None:
        character_options = [
            (f"char_{idx}", name.strip())
            for idx, name in enumerate(request.known_characters)
            if isinstance(name, str) and name.strip()
        ]
    elif session is not None:
        character_options = [
            (char.id, char.canonical_name)
            for char in session.story_graph.characters
        ]
    else:
        character_options = []

    try:
        return await classify_intent(
            api_key=api_key,
            current_sentence=request.current_sentence,
            previous_two_sentences=request.previous_two_sentences,
            pause_ms=request.pause_ms,
            app_state=request.app_state,
            character_options=character_options,
            threshold=current.intent_confidence_threshold,
            model=current.sarvam_prism_model,
        )
    except SarvamApiError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        ) from exc


@app.post("/api/story/paragraph", response_model=StoryStateResponse)
async def post_story_paragraph(http_request: Request, request: StoryParagraphRequest) -> StoryStateResponse:
    """Record a confirmed story sentence into the session's in-memory transcript."""
    current = load_settings()
    _enforce_rate_limit(
        http_request,
        "paragraph",
        per_ip_limit=current.rate_limit_paragraph_per_ip,
    )
    session_id = _require_session_id(request.session_id)
    try:
        return story_engine.append_paragraph(session_id, request.text)
    except SessionLimitExceededError as exc:
        raise HTTPException(
            status_code=413,
            detail={"code": "session_limit_exceeded", "message": str(exc)},
        ) from exc


@app.post("/api/story/language", response_model=StoryLanguageResponse)
async def post_story_language(http_request: Request, request: StoryLanguageRequest) -> StoryLanguageResponse:
    """Switch persistent explanation language and redraw existing story map labels/summary.

    Unsupported languages return supported=false, changed=false, and a polite message
    in the current language without mutating explanation_language.
    Note: Odia canonically uses Sarvam BCP-47 code 'od-IN'.
    """
    current = load_settings()
    _enforce_rate_limit(
        http_request,
        "llm",
        per_ip_limit=current.rate_limit_llm_per_ip,
        global_limit=current.rate_limit_llm_global,
    )
    session_id = _require_session_id(request.session_id)
    requested = request.explanation_language.strip()
    session = story_engine.peek_session(session_id)
    has_graph = bool(
        session is not None
        and (
            session.all_characters
            or session.all_events
            or session.story_graph.summary_lines
        )
    )
    current_lang = session.explanation_language if session is not None else "hi-IN"

    if requested not in SUPPORTED_LANGUAGE_LABELS or not has_graph or requested == current_lang:
        return await story_engine.change_language(session_id, requested, llm_json_fn=None)

    api_key, current = _require_api_key()
    llm_caller = _make_llm_caller(api_key, current.sarvam_llm_model)
    try:
        return await story_engine.change_language(session_id, requested, llm_json_fn=llm_caller)
    except SarvamApiError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        ) from exc


@app.get("/api/story/state", response_model=StoryStateResponse)
async def get_story_state(
    x_panna_session_id: str | None = Header(default=None, alias="X-Panna-Session-Id"),
) -> StoryStateResponse:
    """Return the current in-memory story graph state for a session via header."""
    return story_engine.get_state(_require_session_id(x_panna_session_id))


@app.post("/api/story/explain", response_model=StoryExplainResponse)
async def post_story_explain(http_request: Request, request: StoryExplainRequest) -> StoryExplainResponse:
    """Incrementally update the story graph using only newly read text."""
    current = load_settings()
    _enforce_rate_limit(
        http_request,
        "llm",
        per_ip_limit=current.rate_limit_llm_per_ip,
        global_limit=current.rate_limit_llm_global,
    )
    api_key, current = _require_api_key()
    session_id = _require_session_id(request.session_id)
    llm_caller = _make_llm_caller(api_key, current.sarvam_llm_model)
    try:
        result = await story_engine.explain(
            session_id,
            llm_caller,
            new_text=request.new_text,
            explanation_language=request.explanation_language,
        )
    except SessionLimitExceededError as exc:
        raise HTTPException(
            status_code=413,
            detail={"code": "session_limit_exceeded", "message": str(exc)},
        ) from exc
    except SarvamApiError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        ) from exc

    if result.keyterms:
        await _push_keyterms_to_session(session_id, result.keyterms)
    return result


@app.post("/api/story/who-is", response_model=StoryWhoIsResponse)
async def post_story_who_is(http_request: Request, request: StoryWhoIsRequest) -> StoryWhoIsResponse:
    """Explain one character strictly using text read aloud so far."""
    current = load_settings()
    _enforce_rate_limit(
        http_request,
        "llm",
        per_ip_limit=current.rate_limit_llm_per_ip,
        global_limit=current.rate_limit_llm_global,
    )
    api_key, current = _require_api_key()
    session_id = _require_session_id(request.session_id)
    llm_caller = _make_llm_caller(api_key, current.sarvam_llm_model)
    try:
        return await story_engine.who_is(
            session_id,
            llm_caller,
            character_ref=request.character,
            utterance=request.utterance,
        )
    except SarvamApiError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        ) from exc


@app.post("/api/story/fix-name", response_model=StoryFixNameResponse)
async def post_story_fix_name(http_request: Request, request: StoryFixNameRequest) -> StoryFixNameResponse:
    """Extract corrected name, lock override permanently, and push updated STT keyterms."""
    current = load_settings()
    _enforce_rate_limit(
        http_request,
        "llm",
        per_ip_limit=current.rate_limit_llm_per_ip,
        global_limit=current.rate_limit_llm_global,
    )
    api_key, current = _require_api_key()
    session_id = _require_session_id(request.session_id)
    llm_caller = _make_llm_caller(api_key, current.sarvam_llm_model)
    try:
        result = await story_engine.fix_name(
            session_id,
            llm_caller,
            utterance=request.utterance,
        )
    except SarvamApiError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "invalid_name_correction", "message": str(exc)},
        ) from exc

    pushed = await _push_keyterms_to_session(session_id, result.keyterms)
    return result.model_copy(update={"pushed_to_stt": pushed})


@app.post("/api/tts")
async def post_tts(http_request: Request, request: TtsRequest) -> Response:
    """Synthesize spoken audio via bulbul:v4-flash strictly in memory (audio/wav)."""
    current = load_settings()
    _enforce_rate_limit(
        http_request,
        "tts",
        per_ip_limit=current.rate_limit_tts_per_ip,
        global_limit=current.rate_limit_tts_global,
    )
    api_key, _ = _require_api_key()
    try:
        wav_bytes = await synthesize_speech(
            api_key=api_key,
            text=request.text,
            language_code=request.language_code,
            pace=request.pace,
        )
    except SarvamApiError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        ) from exc
    return Response(
        content=wav_bytes,
        media_type="audio/wav",
        headers={"Cache-Control": "no-store"},
    )


@app.post("/api/intent/confirm-close", response_model=ConfirmCloseResponse)
async def post_confirm_close(http_request: Request, request: ConfirmCloseRequest) -> ConfirmCloseResponse:
    """Classify yes/no confirmation when Panna asks before closing the book."""
    current = load_settings()
    _enforce_rate_limit(
        http_request,
        "llm",
        per_ip_limit=current.rate_limit_llm_per_ip,
        global_limit=current.rate_limit_llm_global,
    )
    api_key, current = _require_api_key()
    session_id = _require_session_id(request.session_id)
    session = story_engine.peek_session(session_id)
    explanation_language = session.explanation_language if session is not None else "hi-IN"
    try:
        return await classify_close_confirmation(
            api_key=api_key,
            utterance=request.utterance,
            explanation_language=explanation_language,
            threshold=current.intent_confidence_threshold,
            model=current.sarvam_prism_model,
        )
    except SarvamApiError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        ) from exc


@app.post("/api/story/recall/start", response_model=RecallStartResponse)
async def post_recall_start(http_request: Request, request: RecallStartRequest) -> RecallStartResponse:
    """Generate 3 short spoiler-free recall questions strictly from read_paragraphs."""
    current = load_settings()
    _enforce_rate_limit(
        http_request,
        "llm",
        per_ip_limit=current.rate_limit_llm_per_ip,
        global_limit=current.rate_limit_llm_global,
    )
    api_key, current = _require_api_key()
    session_id = _require_session_id(request.session_id)
    llm_caller = _make_llm_caller(api_key, current.sarvam_llm_model)
    try:
        return await story_engine.generate_recall_questions(session_id, llm_caller)
    except SarvamApiError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        ) from exc


@app.post("/api/story/recall/feedback", response_model=RecallFeedbackResponse)
async def post_recall_feedback(http_request: Request, request: RecallFeedbackRequest) -> RecallFeedbackResponse:
    """Return concise, warm 1-sentence spoken feedback for one recall answer."""
    current = load_settings()
    _enforce_rate_limit(
        http_request,
        "llm",
        per_ip_limit=current.rate_limit_llm_per_ip,
        global_limit=current.rate_limit_llm_global,
    )
    api_key, current = _require_api_key()
    session_id = _require_session_id(request.session_id)
    llm_caller = _make_llm_caller(api_key, current.sarvam_llm_model)
    try:
        return await story_engine.evaluate_recall_answer(
            session_id,
            llm_caller,
            question=request.question,
            answer=request.answer,
            question_index=request.question_index,
        )
    except SarvamApiError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        ) from exc


@app.post("/api/story/reset", response_model=StoryStateResponse)
async def post_story_reset(request: StoryResetRequest) -> StoryStateResponse:
    """Reset the active chapter state when closing cleanly back to BookCover."""
    session_id = _require_session_id(request.session_id)
    story_engine.reset_session_preserve_language(session_id, keep_language=request.keep_language)
    return story_engine.get_state(session_id)


@app.websocket("/ws/stt")
async def websocket_stt(websocket: WebSocket) -> None:
    """Proxy browser 16 kHz mono linear16 PCM frames to Sarvam saaras:v4."""
    global _ws_connections_global
    current = load_settings()

    if not _is_ws_origin_allowed(websocket, current.cors_origins):
        await websocket.close(code=1008, reason="forbidden_origin")
        return

    client_ip = _get_client_ip(websocket)
    if (
        _ws_connections_global >= MAX_WS_GLOBAL
        or _ws_connections_by_ip.get(client_ip, 0) >= MAX_WS_PER_IP
    ):
        await websocket.close(code=1008, reason="too_many_connections")
        return

    _ws_connections_global += 1
    _ws_connections_by_ip[client_ip] = _ws_connections_by_ip.get(client_ip, 0) + 1
    proxy: SaarasRealtimeProxy | None = None
    session_id: str | None = None

    try:
        await websocket.accept()

        if not current.has_api_key or current.sarvam_api_key is None:
            await _send_event(
                websocket,
                ErrorEvent(
                    code="missing_api_key",
                    message="SARVAM_API_KEY is not configured in backend/.env.",
                ),
            )
            await _send_event(
                websocket,
                StatusEvent(
                    status="error",
                    message="Missing SARVAM_API_KEY. Live transcription is unavailable.",
                ),
            )
            await websocket.close(code=1008, reason="missing_api_key")
            return

        if current.sarvam_stt_model != SARVAM_STT_MODEL:
            await _send_event(
                websocket,
                ErrorEvent(
                    code="unsupported_stt_model",
                    message=f"Expected SARVAM_STT_MODEL={SARVAM_STT_MODEL}.",
                ),
            )
            await _send_event(
                websocket,
                StatusEvent(
                    status="error",
                    message="Unsupported STT model configuration.",
                ),
            )
            await websocket.close(code=1008, reason="unsupported_stt_model")
            return

        # Require first frame to be a valid `init` control message carrying session_id.
        try:
            first_msg = await asyncio.wait_for(
                websocket.receive(),
                timeout=WS_INIT_TIMEOUT_SECONDS,
            )
        except TimeoutError:
            await _send_event(
                websocket,
                ErrorEvent(
                    code="invalid_session_id",
                    message="Timed out waiting for initial session handshake frame.",
                ),
            )
            await websocket.close(code=1008, reason="invalid_session_id")
            return

        if first_msg["type"] == "websocket.disconnect":
            return

        raw_init = first_msg.get("text")
        if raw_init is None or len(raw_init.encode("utf-8")) > MAX_WS_TEXT_FRAME_BYTES:
            await _send_event(
                websocket,
                ErrorEvent(
                    code="invalid_session_id",
                    message="First WebSocket frame must be a valid init JSON control message (<= 8 KB).",
                ),
            )
            await websocket.close(code=1008, reason="invalid_session_id")
            return

        try:
            init_payload: Any = json.loads(raw_init)
            init_control = InitControl.model_validate(init_payload)
            session_id = _require_session_id(init_control.session_id)
        except (json.JSONDecodeError, ValidationError, HTTPException):
            await _send_event(
                websocket,
                ErrorEvent(
                    code="invalid_session_id",
                    message="Invalid init frame or session_id (16-128 URL-safe characters required).",
                ),
            )
            await websocket.close(code=1008, reason="invalid_session_id")
            return

        existing_session = story_engine.peek_session(session_id)
        session_keyterms = existing_session.get_keyterms() if existing_session is not None else []
        initial_keyterms = sanitize_keyterms([*init_control.keyterms, *session_keyterms])

        async def emit_to_browser(event: ServerEvent) -> None:
            await _send_event(websocket, event)

        proxy = SaarasRealtimeProxy(
            api_key=current.sarvam_api_key,
            emit_event=emit_to_browser,
            model=SARVAM_STT_MODEL,
            keyterms=initial_keyterms,
        )
        active_stt_proxies.setdefault(session_id, set()).add(proxy)

        connected = await proxy.connect()
        if not connected:
            await websocket.close(code=1011, reason="upstream_connect_failed")
            return

        deadline = time.monotonic() + MAX_WS_SESSION_SECONDS
        ws_control_state: dict[str, float | None] = {"last_keyterms_update_at": None}

        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                await _send_event(
                    websocket,
                    StatusEvent(
                        status="error",
                        message="Maximum WebSocket session duration reached.",
                    ),
                )
                await websocket.close(code=1000, reason="session_timeout")
                break

            try:
                message = await asyncio.wait_for(websocket.receive(), timeout=remaining)
            except TimeoutError:
                await _send_event(
                    websocket,
                    StatusEvent(
                        status="error",
                        message="Maximum WebSocket session duration reached.",
                    ),
                )
                await websocket.close(code=1000, reason="session_timeout")
                break

            if message["type"] == "websocket.disconnect":
                break

            audio_bytes = message.get("bytes")
            if audio_bytes is not None:
                if len(audio_bytes) > MAX_WS_BINARY_FRAME_BYTES:
                    await _send_event(
                        websocket,
                        ErrorEvent(
                            code="frame_too_large",
                            message="Audio frame exceeded 64 KB limit.",
                        ),
                    )
                    continue
                await proxy.send_audio(audio_bytes)
                continue

            raw_text = message.get("text")
            if raw_text is not None:
                await _handle_control_message(websocket, proxy, raw_text, ws_control_state)
    except WebSocketDisconnect:
        pass
    finally:
        if proxy is not None and session_id is not None:
            session_set = active_stt_proxies.get(session_id)
            if session_set is not None:
                session_set.discard(proxy)
                if not session_set:
                    active_stt_proxies.pop(session_id, None)
        if proxy is not None:
            await proxy.close()
        _ws_connections_global = max(0, _ws_connections_global - 1)
        remaining_ip = _ws_connections_by_ip.get(client_ip, 1) - 1
        if remaining_ip <= 0:
            _ws_connections_by_ip.pop(client_ip, None)
        else:
            _ws_connections_by_ip[client_ip] = remaining_ip


async def _handle_control_message(
    websocket: WebSocket,
    proxy: SaarasRealtimeProxy,
    raw_text: str,
    ws_control_state: dict[str, float | None],
) -> None:
    if len(raw_text.encode("utf-8")) > MAX_WS_TEXT_FRAME_BYTES:
        await _send_event(
            websocket,
            ErrorEvent(
                code="frame_too_large",
                message="Control frame exceeded 8 KB limit.",
            ),
        )
        return

    try:
        payload: Any = json.loads(raw_text)
    except json.JSONDecodeError:
        await _send_event(
            websocket,
            ErrorEvent(
                code="invalid_control_message",
                message="Control frame must be valid JSON.",
            ),
        )
        return

    if not isinstance(payload, dict):
        await _send_event(
            websocket,
            ErrorEvent(
                code="invalid_control_message",
                message="Control frame must be a JSON object.",
            ),
        )
        return

    msg_type = payload.get("type")
    if msg_type == "ping":
        try:
            PingControl.model_validate(payload)
        except ValidationError:
            await _send_event(
                websocket,
                ErrorEvent(
                    code="invalid_control_message",
                    message="Malformed ping control frame.",
                ),
            )
            return
        try:
            await websocket.send_json({"type": "pong", "timestamp": utc_now_iso()})
        except (RuntimeError, WebSocketDisconnect):
            pass
        return

    if msg_type == "update_keyterms":
        now = time.monotonic()
        last_update = ws_control_state.get("last_keyterms_update_at")
        if last_update is not None and (now - last_update) < KEYTERMS_UPDATE_COOLDOWN_SECONDS:
            await _send_event(
                websocket,
                ErrorEvent(
                    code="rate_limited",
                    message="Keyterms updated too frequently. Please wait 2 seconds.",
                ),
            )
            return
        try:
            control = KeytermsControl.model_validate(payload)
        except ValidationError:
            await _send_event(
                websocket,
                ErrorEvent(
                    code="invalid_keyterms",
                    message="update_keyterms requires a 'keyterms' list of strings.",
                ),
            )
            return
        ws_control_state["last_keyterms_update_at"] = now
        await proxy.update_keyterms(control.keyterms)
        return

    await _send_event(
        websocket,
        ErrorEvent(
            code="unknown_control_type",
            message="Unsupported control frame type.",
        ),
    )


# ---------------- Production Single-Container SPA Static Serving ----------------


def _configure_frontend_static(application: FastAPI, dist_dir: Path) -> None:
    index_file = dist_dir / "index.html"
    if not dist_dir.is_dir() or not index_file.is_file():
        return

    assets_dir = dist_dir / "assets"
    if assets_dir.is_dir():
        application.mount(
            "/assets",
            StaticFiles(directory=str(assets_dir)),
            name="frontend-assets",
        )

    @application.get("/{full_path:path}", include_in_schema=False)
    async def serve_spa(full_path: str) -> FileResponse:
        # Never shadow API or WebSocket namespaces.
        if full_path.startswith(("api/", "ws/")) or full_path in ("api", "ws"):
            raise HTTPException(status_code=404, detail="Not found")
        if full_path:
            candidate = (dist_dir / full_path).resolve()
            if candidate.is_relative_to(dist_dir) and candidate.is_file():
                return FileResponse(str(candidate))
        return FileResponse(str(index_file))


_configure_frontend_static(app, FRONTEND_DIST_DIR)
