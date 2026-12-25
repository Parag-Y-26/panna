"""Deployment hardening invariants: credit caps, proxy trust, slim runtime."""

from __future__ import annotations

from pathlib import Path

import main as backend_main
import sarvam_client

REPO_ROOT = Path(__file__).resolve().parent.parent.parent


def test_ws_session_cap_is_15_minutes() -> None:
    assert backend_main.MAX_WS_SESSION_SECONDS == 900


def test_global_rate_limits_are_tightened_for_credit_protection() -> None:
    assert sarvam_client.DEFAULT_RATE_LIMIT_LLM_GLOBAL <= 120
    assert sarvam_client.DEFAULT_RATE_LIMIT_TTS_GLOBAL <= 60
    assert backend_main.RATE_LIMIT_WS_HANDSHAKE_GLOBAL <= 60


def test_dockerfile_wires_forwarded_allow_ips_without_wildcard() -> None:
    dockerfile = (REPO_ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert '--forwarded-allow-ips=\\"${FORWARDED_ALLOW_IPS:-127.0.0.1}\\"' in dockerfile
    assert "--forwarded-allow-ips='*'" not in dockerfile
    assert '--forwarded-allow-ips=\\"*\\"' not in dockerfile
    assert "--workers 1" in dockerfile


def test_render_yaml_sets_proxy_cidrs_and_tight_limits() -> None:
    render = (REPO_ROOT / "render.yaml").read_text(encoding="utf-8")
    assert "10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,127.0.0.1" in render
    assert 'key: RATE_LIMIT_LLM_GLOBAL\n        value: "120"' in render
    assert 'key: RATE_LIMIT_TTS_GLOBAL\n        value: "60"' in render


def test_sarvamai_is_not_a_runtime_dependency() -> None:
    for name in ("main.py", "sarvam_client.py", "story_engine.py", "schemas.py"):
        source = (REPO_ROOT / "backend" / name).read_text(encoding="utf-8")
        assert "import sarvamai" not in source and "from sarvamai" not in source
    lock = (REPO_ROOT / "backend" / "requirements.lock").read_text(encoding="utf-8")
    assert "sarvamai==" not in lock
