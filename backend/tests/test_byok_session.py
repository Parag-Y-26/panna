"""BYOK session cookie vault, validation, and companion_name propagation tests."""

from __future__ import annotations

from unittest.mock import patch

import config as backend_config
import main as backend_main
import pytest
import sarvam_client
from fastapi.testclient import TestClient
from schemas import (
    IntentRequest,
    LlmStoryPatch,
    StoryCharacter,
    sanitize_companion_name,
)
from story_engine import StoryEngine


def _settings(**overrides):
    base = {
        "sarvam_api_key": None,
        "sarvam_stt_model": "saaras:v4",
        "sarvam_prism_model": "sarvam-prism",
        "sarvam_llm_model": "sarvam-105b",
        "intent_confidence_threshold": 0.7,
        "cors_origins": ["http://localhost:5173"],
        "sleep_timeout_seconds": 120,
        "env_file_exists": False,
    }
    base.update(overrides)
    return sarvam_client.BackendSettings(**base)


def test_encrypt_decrypt_round_trip() -> None:
    token = backend_config.encrypt_api_key("sk-secret-key-123")
    assert token != "sk-secret-key-123"
    assert backend_config.decrypt_api_key(token) == "sk-secret-key-123"
    assert backend_config.decrypt_api_key("not-a-valid-token") is None


def test_session_status_reports_none_without_key() -> None:
    client = TestClient(backend_main.app)
    with patch.object(backend_main, "load_settings", return_value=_settings()):
        response = client.get("/api/session/status")
    assert response.status_code == 200
    assert response.json() == {"configured": False, "source": "none"}


def test_session_status_reports_server_env() -> None:
    client = TestClient(backend_main.app)
    with patch.object(backend_main, "load_settings", return_value=_settings(sarvam_api_key="server-key")):
        response = client.get("/api/session/status")
    assert response.json() == {"configured": True, "source": "server_env"}


def test_configure_200_sets_httponly_strict_cookie() -> None:
    client = TestClient(backend_main.app)

    async def fake_validate(api_key: str, **kwargs) -> str:
        return "ok"

    with (
        patch.object(backend_main, "load_settings", return_value=_settings()),
        patch.object(backend_main, "validate_sarvam_key", fake_validate),
    ):
        response = client.post("/api/session/configure", json={"api_key": "sk-good-key-123"})
    assert response.status_code == 200
    assert response.json() == {"configured": True, "source": "cookie"}
    set_cookie = response.headers.get("set-cookie", "")
    assert "HttpOnly" in set_cookie
    assert "SameSite=strict" in set_cookie or "samesite=strict" in set_cookie.lower()
    assert "Path=/" in set_cookie
    # The raw key must never be echoed.
    assert "sk-good-key-123" not in response.text


def test_configure_403_returns_401_invalid_key() -> None:
    client = TestClient(backend_main.app)

    async def fake_validate(api_key: str, **kwargs) -> str:
        raise sarvam_client.SarvamApiError(
            "invalid_key",
            "That Sarvam key was not recognized — please check and try again.",
            status_code=401,
        )

    with (
        patch.object(backend_main, "load_settings", return_value=_settings()),
        patch.object(backend_main, "validate_sarvam_key", fake_validate),
    ):
        response = client.post("/api/session/configure", json={"api_key": "sk-bad-key-123"})
    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "invalid_key"


def test_configure_402_returns_insufficient_credits() -> None:
    client = TestClient(backend_main.app)

    async def fake_validate(api_key: str, **kwargs) -> str:
        raise sarvam_client.SarvamApiError(
            "insufficient_credits",
            "This Sarvam key has no credits remaining — top up on the Sarvam Dashboard.",
            status_code=402,
        )

    with (
        patch.object(backend_main, "load_settings", return_value=_settings()),
        patch.object(backend_main, "validate_sarvam_key", fake_validate),
    ):
        response = client.post("/api/session/configure", json={"api_key": "sk-empty-key-123"})
    assert response.status_code == 402
    assert response.json()["detail"]["code"] == "insufficient_credits"


def test_cookie_round_trip_authenticates_http_endpoint() -> None:
    client = TestClient(backend_main.app)
    settings = _settings()

    async def fake_validate(api_key: str, **kwargs) -> str:
        return "ok"

    with (
        patch.object(backend_main, "load_settings", return_value=settings),
        patch.object(backend_main, "validate_sarvam_key", fake_validate),
    ):
        configure = client.post("/api/session/configure", json={"api_key": "sk-cookie-key-123"})
    assert configure.status_code == 200

    # With the cookie set, /api/session/status reports cookie source.
    with patch.object(backend_main, "load_settings", return_value=settings):
        status = client.get("/api/session/status")
    assert status.json() == {"configured": True, "source": "cookie"}

    # The cookie authenticates a real HTTP endpoint (no server env key configured).
    with patch.object(backend_main, "load_settings", return_value=settings):
        health = client.get("/api/health")
    assert health.status_code == 200
    # A protected endpoint resolves the decrypted cookie key (not 503 missing_api_key).
    with patch.object(backend_main, "load_settings", return_value=settings):
        intent = client.post(
            "/api/intent", json={"session_id": "cookie-session-0001", "current_sentence": "Hi."}
        )
    assert intent.status_code != 503


def test_byok_bypasses_global_cap_but_keeps_per_ip() -> None:
    client = TestClient(backend_main.app)
    settings = _settings(
        sarvam_api_key=None,
        rate_limit_llm_per_ip=2,
        rate_limit_llm_global=1,
    )

    async def fake_validate(api_key: str, **kwargs) -> str:
        return "ok"

    with (
        patch.object(backend_main, "load_settings", return_value=settings),
        patch.object(backend_main, "validate_sarvam_key", fake_validate),
    ):
        client.post("/api/session/configure", json={"api_key": "sk-byok-key-123"})

    # BYOK: global cap (1) is bypassed; per-IP cap (2) still applies.
    with patch.object(backend_main, "load_settings", return_value=settings):
        r1 = client.post("/api/intent", json={"session_id": "byok-session-0001", "current_sentence": "Hi."})
        r2 = client.post("/api/intent", json={"session_id": "byok-session-0001", "current_sentence": "Yo."})
        r3 = client.post("/api/intent", json={"session_id": "byok-session-0001", "current_sentence": "No."})
    # First two pass the rate limiter (then hit upstream/503); third is per-IP limited.
    assert r1.status_code != 429
    assert r2.status_code != 429
    assert r3.status_code == 429


def test_companion_name_sanitization() -> None:
    assert sanitize_companion_name("  Tara\n") == "Tara"
    assert sanitize_companion_name("") == "Panna"
    assert sanitize_companion_name(None) == "Panna"
    assert sanitize_companion_name("x" * 100) == "x" * 32


def test_companion_name_propagates_into_prism_criteria() -> None:
    payload = sarvam_client.build_prism_intent_payload(
        current_sentence="Tara, what just happened?",
        previous_two_sentences=[],
        pause_ms=0,
        app_state="READING",
        companion_name="Tara",
    )
    assert "Tara" in payload["questions"]["intent"]["instructions"]
    assert "panna_mentioned" not in payload["state"]
    # Default companion name still appears in the instructions.
    default_payload = sarvam_client.build_prism_intent_payload(
        current_sentence="Panna, what just happened?",
        previous_two_sentences=[],
        pause_ms=0,
        app_state="READING",
    )
    assert "Panna" in default_payload["questions"]["intent"]["instructions"]


@pytest.mark.asyncio
async def test_companion_name_propagates_into_story_engine_prompt() -> None:
    engine = StoryEngine()
    sid = "companion-prompt-0001"
    captured: dict[str, str] = {}

    async def llm(sys_p: str, usr: str, name: str, schema: dict, model: type, **kwargs):
        captured["sys"] = sys_p
        return LlmStoryPatch(
            upsert_characters=[
                StoryCharacter(id="c1", canonical_name="Ravi", aliases=[], uncertain=False, short_bio="Boy")
            ],
            add_relationships=[],
            add_events=["Ravi walked."],
            summary_lines=["Ravi walked."],
        )

    await engine.explain(sid, llm, new_text="Ravi walked.", companion_name="Tara")
    assert "Tara's" in captured["sys"]
    assert "NO-SPOILER" in captured["sys"] or "spoiler" in captured["sys"].lower()


def test_intent_request_sanitizes_companion_name() -> None:
    req = IntentRequest.model_validate(
        {"session_id": "a" * 16, "current_sentence": "Hello.", "companion_name": "  Tara\n"}
    )
    assert req.companion_name == "Tara"


def test_cookie_round_trip_authenticates_ws_handshake() -> None:
    """The encrypted BYOK cookie authenticates the /ws/stt handshake (no server key)."""
    client = TestClient(backend_main.app)
    settings = _settings()

    async def fake_validate(api_key: str, **kwargs) -> str:
        return "ok"

    captured_keys: list[str] = []

    class _CapturingProxy:
        def __init__(self, *, api_key, emit_event, model, keyterms=None, language_code=None, mode=None) -> None:
            captured_keys.append(api_key)

        async def connect(self) -> bool:
            return True

        async def close(self) -> None:
            return None

    with (
        patch.object(backend_main, "load_settings", return_value=settings),
        patch.object(backend_main, "validate_sarvam_key", fake_validate),
    ):
        configure = client.post("/api/session/configure", json={"api_key": "sk-ws-key-123"})
    assert configure.status_code == 200

    with (
        patch.object(backend_main, "load_settings", return_value=settings),
        patch.object(backend_main, "SaarasRealtimeProxy", _CapturingProxy),
        client.websocket_connect("/ws/stt") as ws,
    ):
        ws.send_json({"type": "init", "session_id": "ws-byok-session-0001"})
        ws.send_json({"type": "ping"})
        assert ws.receive_json().get("type") == "pong"

    assert captured_keys == ["sk-ws-key-123"]
