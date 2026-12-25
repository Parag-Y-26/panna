"""Sliding-window rate limiter and HTTP 429 tests."""

from __future__ import annotations

from unittest.mock import patch

import main as backend_main
import sarvam_client
from fastapi.testclient import TestClient


def test_sliding_window_per_ip_and_global_limits() -> None:
    limiter = backend_main._SlidingWindowLimiter(window_seconds=60.0, max_buckets=20)
    assert limiter.check_and_record("llm", "10.0.0.1", per_ip_limit=2)[0] is True
    assert limiter.check_and_record("llm", "10.0.0.1", per_ip_limit=2)[0] is True
    allowed, retry_after = limiter.check_and_record("llm", "10.0.0.1", per_ip_limit=2)
    assert allowed is False and retry_after >= 1

    g_lim = backend_main._SlidingWindowLimiter(window_seconds=60.0, max_buckets=20)
    assert g_lim.check_and_record("tts", "10.0.0.1", per_ip_limit=10, global_limit=2)[0] is True
    assert g_lim.check_and_record("tts", "10.0.0.2", per_ip_limit=10, global_limit=2)[0] is True
    allowed, _ = g_lim.check_and_record("tts", "10.0.0.3", per_ip_limit=10, global_limit=2)
    assert allowed is False


def test_sliding_window_cost_consumes_multiple_tokens() -> None:
    limiter = backend_main._SlidingWindowLimiter(window_seconds=60.0, max_buckets=20)
    allowed, _ = limiter.check_and_record("tts", "10.0.0.1", per_ip_limit=2, cost=3)
    assert allowed is False
    allowed, _ = limiter.check_and_record("tts", "10.0.0.1", per_ip_limit=3, cost=3)
    assert allowed is True
    allowed, _ = limiter.check_and_record("tts", "10.0.0.1", per_ip_limit=3, cost=1)
    assert allowed is False


def test_sliding_window_bucket_memory_is_bounded() -> None:
    limiter = backend_main._SlidingWindowLimiter(window_seconds=60.0, max_buckets=10)
    for i in range(40):
        limiter.check_and_record("llm", f"10.0.0.{i}", per_ip_limit=5, global_limit=500)
    assert len(limiter._buckets) <= 10


def test_http_429_with_retry_after_header() -> None:
    tight = sarvam_client.BackendSettings(
        sarvam_api_key=None,
        sarvam_stt_model="saaras:v4",
        sarvam_prism_model="sarvam-prism",
        sarvam_llm_model="sarvam-105b",
        intent_confidence_threshold=0.7,
        cors_origins=["http://localhost:5173"],
        sleep_timeout_seconds=120,
        env_file_exists=False,
        rate_limit_llm_per_ip=2,
        rate_limit_llm_global=10,
    )
    client = TestClient(backend_main.app)
    with patch.object(backend_main, "load_settings", return_value=tight):
        sid = "rate-limit-session-0001"
        r1 = client.post("/api/intent", json={"session_id": sid, "current_sentence": "Hello."})
        r2 = client.post("/api/intent", json={"session_id": sid, "current_sentence": "World."})
        r3 = client.post("/api/intent", json={"session_id": sid, "current_sentence": "Blocked."})
    assert r1.status_code == 503
    assert r2.status_code == 503
    assert r3.status_code == 429
    assert r3.json()["detail"]["code"] == "rate_limited"
    assert int(r3.headers.get("Retry-After", "0")) >= 1


def test_tts_chunk_weighted_rate_limit() -> None:
    tight = sarvam_client.BackendSettings(
        sarvam_api_key=None,
        sarvam_stt_model="saaras:v4",
        sarvam_prism_model="sarvam-prism",
        sarvam_llm_model="sarvam-105b",
        intent_confidence_threshold=0.7,
        cors_origins=["http://localhost:5173"],
        sleep_timeout_seconds=120,
        env_file_exists=False,
        rate_limit_tts_per_ip=2,
        rate_limit_tts_global=10,
    )
    long_text = ("Sentence one. " * 400)[:5000]
    client = TestClient(backend_main.app)
    with patch.object(backend_main, "load_settings", return_value=tight):
        response = client.post("/api/tts", json={"text": long_text, "language_code": "hi-IN"})
    assert response.status_code == 429
    assert response.json()["detail"]["code"] == "rate_limited"
