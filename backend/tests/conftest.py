"""Shared pytest fixtures for isolated backend unit tests."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main as backend_main
import sarvam_client


def _reset_state() -> None:
    backend_main.story_engine._sessions.clear()
    backend_main.rate_limiter.reset()
    backend_main._ws_connections_global = 0
    backend_main._ws_connections_by_ip.clear()
    backend_main.active_stt_proxies.clear()
    sarvam_client.clear_settings_cache()


@pytest.fixture(autouse=True)
def reset_backend_state():
    """Reset all process-local state before and after every test."""
    _reset_state()
    yield
    _reset_state()
