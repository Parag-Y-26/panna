"""CLI smoke test for all 4 Sarvam AI endpoints used by Panna.

Never prints SARVAM_API_KEY and never saves audio bytes to disk.
"""

from __future__ import annotations

import asyncio
import sys
from collections.abc import Awaitable, Callable

import httpx
from sarvam_client import (
    ODIA_LANGUAGE_CODE,
    SARVAM_CHAT_URL,
    SARVAM_LLM_MODEL,
    SARVAM_PRISM_MODEL,
    SARVAM_PRISM_URL,
    SARVAM_STT_MODEL,
    SARVAM_STT_WS_URL,
    SARVAM_TTS_MODEL,
    SARVAM_TTS_URL,
    check_bulbul_tts_endpoint,
    check_prism_endpoint,
    check_saaras_handshake,
    check_sarvam_105b_endpoint,
    load_settings,
)
from websockets.exceptions import InvalidStatus, WebSocketException

CheckFn = Callable[[str], Awaitable[str]]


def _format_error(exc: Exception) -> str:
    if isinstance(exc, InvalidStatus):
        return f"HTTP {exc.response.status_code} during WebSocket handshake"
    if isinstance(exc, httpx.HTTPStatusError):
        return f"HTTP {exc.response.status_code} from endpoint"
    if isinstance(exc, httpx.TimeoutException):
        return "request timed out"
    if isinstance(exc, TimeoutError):
        return "operation timed out"
    if isinstance(exc, (httpx.HTTPError, WebSocketException, OSError)):
        return f"{type(exc).__name__}"
    return str(exc) or type(exc).__name__


async def run_smoke_tests() -> int:
    settings = load_settings()
    env_status = "found" if settings.env_file_exists else "not found"
    key_status = "present" if settings.has_api_key else "missing"
    print(f"backend/.env: {env_status}")
    print(f"SARVAM_API_KEY: {key_status} (value never printed)")
    print(f"Odia TTS language code check: {ODIA_LANGUAGE_CODE}")

    checks: list[tuple[str, str, CheckFn]] = [
        (f"{SARVAM_STT_MODEL} (WS)", SARVAM_STT_WS_URL, check_saaras_handshake),
        (f"{SARVAM_PRISM_MODEL} (POST)", SARVAM_PRISM_URL, check_prism_endpoint),
        (f"{SARVAM_LLM_MODEL} (POST)", SARVAM_CHAT_URL, check_sarvam_105b_endpoint),
        (f"{SARVAM_TTS_MODEL} (POST, {ODIA_LANGUAGE_CODE})", SARVAM_TTS_URL, check_bulbul_tts_endpoint),
        (
            f"{SARVAM_TTS_MODEL} (POST, ml-IN)",
            SARVAM_TTS_URL,
            lambda key: check_bulbul_tts_endpoint(key, language_code="ml-IN"),
        ),
        (
            f"{SARVAM_TTS_MODEL} (POST, od-IN)",
            SARVAM_TTS_URL,
            lambda key: check_bulbul_tts_endpoint(key, language_code="od-IN"),
        ),
    ]

    if not settings.has_api_key or settings.sarvam_api_key is None:
        print("\nSkipping live API checks because SARVAM_API_KEY is missing or placeholder.")
        for label, endpoint, _ in checks:
            print(f"[SKIP] {label} -> {endpoint} (set SARVAM_API_KEY in backend/.env)")
        return 0

    print()
    failures = 0
    for label, endpoint, check in checks:
        try:
            detail = await check(settings.sarvam_api_key)
            print(f"[PASS] {label} -> {endpoint} ({detail})")
        except Exception as exc:  # noqa: BLE001 - CLI reports per-endpoint failures
            failures += 1
            print(f"[FAIL] {label} -> {endpoint} ({_format_error(exc)})")

    return 1 if failures else 0


def main() -> None:
    try:
        exit_code = asyncio.run(run_smoke_tests())
    except KeyboardInterrupt:
        print("\nSmoke test interrupted.")
        exit_code = 130
    except Exception as exc:  # noqa: BLE001 - CLI top-level error boundary
        print(f"[FAIL] Smoke test runner error: {_format_error(exc)}")
        exit_code = 1
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
