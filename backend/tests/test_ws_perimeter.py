"""WebSocket origin, handshake rate-limit, and security-header tests."""

from __future__ import annotations

from unittest.mock import patch

import main as backend_main
import sarvam_client
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect


class _NoopProxy:
    def __init__(self, *, api_key, emit_event, model, keyterms=None, language_code=None, mode=None) -> None:
        pass

    async def connect(self) -> bool:
        return True

    async def close(self) -> None:
        return None


def _settings(*, env: str, cors: list[str]) -> sarvam_client.BackendSettings:
    return sarvam_client.BackendSettings(
        sarvam_api_key="test-key",
        sarvam_stt_model="saaras:v4",
        sarvam_prism_model="sarvam-prism",
        sarvam_llm_model="sarvam-105b",
        intent_confidence_threshold=0.7,
        cors_origins=cors,
        sleep_timeout_seconds=120,
        env_file_exists=False,
        env=env,
    )


def test_missing_origin_rejected_in_production() -> None:
    prod = _settings(env="production", cors=["https://panna.example.com"])
    client = TestClient(backend_main.app)
    rejected = False
    with (
        patch.object(backend_main, "load_settings", return_value=prod),
        patch.object(backend_main, "SaarasRealtimeProxy", _NoopProxy),
    ):
        try:
            with client.websocket_connect("/ws/stt"):
                pass
        except WebSocketDisconnect as exc:
            rejected = exc.code == 1008
    assert rejected


def test_missing_origin_allowed_in_dev() -> None:
    dev = _settings(env="development", cors=["http://localhost:5173"])
    client = TestClient(backend_main.app)
    with (
        patch.object(backend_main, "load_settings", return_value=dev),
        patch.object(backend_main, "SaarasRealtimeProxy", _NoopProxy),
        client.websocket_connect("/ws/stt") as ws,
    ):
        ws.send_json({"type": "init", "session_id": "ws-dev-no-origin-01"})
        ws.send_json({"type": "ping"})
        assert ws.receive_json().get("type") == "pong"


def test_disallowed_origin_rejected() -> None:
    dev = _settings(env="development", cors=["http://localhost:5173"])
    client = TestClient(backend_main.app)
    rejected = False
    with (
        patch.object(backend_main, "load_settings", return_value=dev),
        patch.object(backend_main, "SaarasRealtimeProxy", _NoopProxy),
    ):
        try:
            with client.websocket_connect(
                "/ws/stt", headers={"origin": "https://evil.example", "host": "127.0.0.1:8000"}
            ):
                pass
        except WebSocketDisconnect as exc:
            rejected = exc.code == 1008
    assert rejected


def test_ws_handshake_rate_limit_triggers() -> None:
    dev = _settings(env="development", cors=["http://localhost:5173"])
    client = TestClient(backend_main.app)
    limited = False
    with (
        patch.object(backend_main, "load_settings", return_value=dev),
        patch.object(backend_main, "SaarasRealtimeProxy", _NoopProxy),
    ):
        for _ in range(backend_main.RATE_LIMIT_WS_HANDSHAKE_PER_IP):
            with client.websocket_connect("/ws/stt") as ws:
                ws.send_json({"type": "init", "session_id": "ws-handshake-loop-01"})
                ws.send_json({"type": "ping"})
                ws.receive_json()
        try:
            with client.websocket_connect("/ws/stt"):
                pass
        except WebSocketDisconnect as exc:
            limited = exc.code == 1008 and exc.reason == "rate_limited"
    assert limited


def test_security_headers_present_on_http_response() -> None:
    client = TestClient(backend_main.app)
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.headers.get("X-Frame-Options") == "DENY"
    assert response.headers.get("X-Content-Type-Options") == "nosniff"
    assert response.headers.get("Referrer-Policy") == "no-referrer"
    assert "microphone=(self)" in response.headers.get("Permissions-Policy", "")
    csp = response.headers.get("Content-Security-Policy", "")
    connect_src = csp.split("connect-src", 1)[1].split(";", 1)[0].split()
    assert "ws:" not in connect_src and "wss:" not in connect_src


def test_production_csp_has_no_ws_wildcards() -> None:
    prod = _settings(env="production", cors=["https://panna.example.com"])
    csp = backend_main.build_content_security_policy(prod)
    connect_src = csp.split("connect-src", 1)[1].split(";", 1)[0].strip()
    assert connect_src == "'self'"
