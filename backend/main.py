"""Panna Phase 3 FastAPI server: saaras:v4 STT WS, Prism intent, Sarvam-105B story map & SPA serving."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, TypeVar

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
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
from story_engine import SUPPORTED_LANGUAGE_LABELS, StoryEngine

TModel = TypeVar("TModel", bound=BaseModel)

MAX_WS_BINARY_FRAME_BYTES = 65_536
SESSION_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
DEFAULT_FRONTEND_DIST = Path(__file__).resolve().parent.parent / "frontend" / "dist"
FRONTEND_DIST_DIR = Path(os.getenv("FRONTEND_DIST_DIR", str(DEFAULT_FRONTEND_DIST))).resolve()

settings = load_settings()
story_engine = StoryEngine()
active_stt_proxies: dict[str, set[SaarasRealtimeProxy]] = {}

app = FastAPI(title="Panna Backend (Phase 4)", version="0.4.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)


def _normalize_session_id(raw: str | None) -> str:
    if not raw:
        return "default"
    cleaned = raw.strip()
    if not cleaned or not SESSION_ID_PATTERN.fullmatch(cleaned):
        return "default"
    return cleaned


def _parse_keyterms_query(raw: str | None) -> tuple[list[str], str | None]:
    if not raw:
        return [], None
    if len(raw) > 4096:
        return [], "keyterms query parameter is too large."
    try:
        parsed: Any = json.loads(raw)
    except json.JSONDecodeError:
        return [], "keyterms query parameter must be a JSON string array."
    if not isinstance(parsed, list) or not all(isinstance(item, str) for item in parsed):
        return [], "keyterms query parameter must be a JSON string array."
    return sanitize_keyterms(parsed), None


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
async def post_intent(request: IntentRequest) -> IntentResponse:
    """Classify one finalized utterance via sarvam-prism with 0.7 threshold fallback."""
    api_key, current = _require_api_key()
    session_id = _normalize_session_id(request.session_id)
    session = story_engine.get_session(session_id)

    if request.known_characters is not None:
        character_options = [
            (f"char_{idx}", name.strip())
            for idx, name in enumerate(request.known_characters)
            if isinstance(name, str) and name.strip()
        ]
    else:
        character_options = [
            (char.id, char.canonical_name)
            for char in session.story_graph.characters
        ]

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
async def post_story_paragraph(request: StoryParagraphRequest) -> StoryStateResponse:
    """Record a confirmed story sentence into the session's in-memory transcript."""
    session_id = _normalize_session_id(request.session_id)
    return story_engine.append_paragraph(session_id, request.text)


@app.post("/api/story/language", response_model=StoryLanguageResponse)
async def post_story_language(request: StoryLanguageRequest) -> StoryLanguageResponse:
    """Switch persistent explanation language and redraw existing story map labels/summary.

    Unsupported languages return supported=false, changed=false, and a polite message
    in the current language without mutating explanation_language.
    Note: Odia canonically uses Sarvam BCP-47 code 'od-IN'.
    """
    session_id = _normalize_session_id(request.session_id)
    requested = request.explanation_language.strip()
    session = story_engine.get_session(session_id)
    has_graph = bool(
        session.all_characters
        or session.all_events
        or session.story_graph.summary_lines
    )

    if requested not in SUPPORTED_LANGUAGE_LABELS or not has_graph or requested == session.explanation_language:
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
async def get_story_state(session_id: str = "default") -> StoryStateResponse:
    """Return the current in-memory story graph state for a session."""
    return story_engine.get_state(_normalize_session_id(session_id))


@app.post("/api/story/explain", response_model=StoryExplainResponse)
async def post_story_explain(request: StoryExplainRequest) -> StoryExplainResponse:
    """Incrementally update the story graph using only newly read text."""
    api_key, current = _require_api_key()
    session_id = _normalize_session_id(request.session_id)
    llm_caller = _make_llm_caller(api_key, current.sarvam_llm_model)
    try:
        result = await story_engine.explain(
            session_id,
            llm_caller,
            new_text=request.new_text,
            explanation_language=request.explanation_language,
        )
    except SarvamApiError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        ) from exc

    if result.keyterms:
        await _push_keyterms_to_session(session_id, result.keyterms)
    return result


@app.post("/api/story/who-is", response_model=StoryWhoIsResponse)
async def post_story_who_is(request: StoryWhoIsRequest) -> StoryWhoIsResponse:
    """Explain one character strictly using text read aloud so far."""
    api_key, current = _require_api_key()
    session_id = _normalize_session_id(request.session_id)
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
async def post_story_fix_name(request: StoryFixNameRequest) -> StoryFixNameResponse:
    """Extract corrected name, lock override permanently, and push updated STT keyterms."""
    api_key, current = _require_api_key()
    session_id = _normalize_session_id(request.session_id)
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
async def post_tts(request: TtsRequest) -> Response:
    """Synthesize spoken audio via bulbul:v4-flash strictly in memory (audio/wav)."""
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
async def post_confirm_close(request: ConfirmCloseRequest) -> ConfirmCloseResponse:
    """Classify yes/no confirmation when Panna asks before closing the book."""
    api_key, current = _require_api_key()
    session_id = _normalize_session_id(request.session_id)
    session = story_engine.get_session(session_id)
    try:
        return await classify_close_confirmation(
            api_key=api_key,
            utterance=request.utterance,
            explanation_language=session.explanation_language,
            threshold=current.intent_confidence_threshold,
            model=current.sarvam_prism_model,
        )
    except SarvamApiError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        ) from exc


@app.post("/api/story/recall/start", response_model=RecallStartResponse)
async def post_recall_start(request: RecallStartRequest) -> RecallStartResponse:
    """Generate 3 short spoiler-free recall questions strictly from read_paragraphs."""
    api_key, current = _require_api_key()
    session_id = _normalize_session_id(request.session_id)
    llm_caller = _make_llm_caller(api_key, current.sarvam_llm_model)
    try:
        return await story_engine.generate_recall_questions(session_id, llm_caller)
    except SarvamApiError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        ) from exc


@app.post("/api/story/recall/feedback", response_model=RecallFeedbackResponse)
async def post_recall_feedback(request: RecallFeedbackRequest) -> RecallFeedbackResponse:
    """Return concise, warm 1-sentence spoken feedback for one recall answer."""
    api_key, current = _require_api_key()
    session_id = _normalize_session_id(request.session_id)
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
    session_id = _normalize_session_id(request.session_id)
    story_engine.reset_session_preserve_language(session_id, keep_language=request.keep_language)
    return story_engine.get_state(session_id)


@app.websocket("/ws/stt")
async def websocket_stt(websocket: WebSocket) -> None:
    """Proxy browser 16 kHz mono linear16 PCM frames to Sarvam saaras:v4."""
    await websocket.accept()
    current = load_settings()
    session_id = _normalize_session_id(websocket.query_params.get("session_id"))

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

    query_keyterms, keyterm_error = _parse_keyterms_query(websocket.query_params.get("keyterms"))
    if keyterm_error:
        await _send_event(
            websocket,
            ErrorEvent(code="invalid_keyterms", message=keyterm_error),
        )

    session_keyterms = story_engine.get_session(session_id).get_keyterms()
    initial_keyterms = sanitize_keyterms([*query_keyterms, *session_keyterms])

    async def emit_to_browser(event: ServerEvent) -> None:
        await _send_event(websocket, event)

    proxy = SaarasRealtimeProxy(
        api_key=current.sarvam_api_key,
        emit_event=emit_to_browser,
        model=SARVAM_STT_MODEL,
        keyterms=initial_keyterms,
    )
    active_stt_proxies.setdefault(session_id, set()).add(proxy)

    try:
        connected = await proxy.connect()
        if not connected:
            await websocket.close(code=1011, reason="upstream_connect_failed")
            return

        while True:
            message = await websocket.receive()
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
                await _handle_control_message(websocket, proxy, raw_text)
    except WebSocketDisconnect:
        pass
    finally:
        session_set = active_stt_proxies.get(session_id)
        if session_set is not None:
            session_set.discard(proxy)
            if not session_set:
                active_stt_proxies.pop(session_id, None)
        await proxy.close()


async def _handle_control_message(
    websocket: WebSocket,
    proxy: SaarasRealtimeProxy,
    raw_text: str,
) -> None:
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
