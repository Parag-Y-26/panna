"""Diagnostic-report regression tests: STT language propagation, config.update, Marathi script."""

from __future__ import annotations

import asyncio
import json

import main as backend_main
import sarvam_client
from schemas import ErrorEvent, TranscriptEvent


def _parse(raw: str):
    event, _ = sarvam_client.parse_upstream_event(
        raw,
        last_final_monotonic=None,
        now_monotonic=1.0,
    )
    return event


def test_transcript_partial_forwards_mr_hi_and_or_language_codes() -> None:
    cases = [
        ("mr-IN", "मीरा घरात आली.", 0.91),
        ("hi-IN", "रवि नदीकाठी गेला.", 0.88),
        ("or-IN", "ନମସ୍କାର", 0.84),
    ]
    for raw_lang, text, prob in cases:
        event = _parse(
            json.dumps(
                {
                    "event": "transcript.partial",
                    "text": text,
                    "language_code": raw_lang,
                    "language_probability": prob,
                }
            )
        )
        assert isinstance(event, TranscriptEvent)
        expected_lang = "od-IN" if raw_lang == "or-IN" else raw_lang
        assert event.type == "partial"
        assert event.language_code == expected_lang
        assert event.language_probability == prob


def test_transcript_final_forwards_mr_hi_and_or_language_codes() -> None:
    cases = [
        ("mr-IN", "मीरा घरात आली.", 0.93),
        ("hi-IN", "रवि नदीकाठी गेला.", 0.90),
        ("or-IN", "ନମସ୍କାର", 0.86),
    ]
    for raw_lang, text, prob in cases:
        event = _parse(
            json.dumps(
                {
                    "event": "transcript.final",
                    "text": text,
                    "language": raw_lang,
                    "language_confidence": prob,
                }
            )
        )
        assert isinstance(event, TranscriptEvent)
        expected_lang = "od-IN" if raw_lang == "or-IN" else raw_lang
        assert event.type == "final"
        assert event.language_code == expected_lang
        assert event.language_probability == prob


def test_odia_normalization_is_bidirectional_at_the_stt_boundary() -> None:
    # Outbound: Panna canonical od-IN -> saaras:v4 Realtime or-IN.
    assert sarvam_client.normalize_outbound_stt_lang_code("od-IN") == "or-IN"
    assert sarvam_client.normalize_outbound_stt_lang_code("or-IN") == "or-IN"
    url = sarvam_client.build_saaras_ws_url(language_code="od-IN")
    assert "language_code=or-IN" in url
    assert "language_code=od-IN" not in url

    # Inbound: saaras:v4 Realtime or-IN -> Panna canonical od-IN.
    assert sarvam_client.normalize_inbound_stt_lang_code("or-IN") == "od-IN"
    assert sarvam_client.normalize_inbound_stt_lang_code("od-IN") == "od-IN"

    # Round-trip through the boundary helpers is stable.
    assert (
        sarvam_client.normalize_inbound_stt_lang_code(
            sarvam_client.normalize_outbound_stt_lang_code("od-IN")
        )
        == "od-IN"
    )


def test_parse_upstream_event_omits_language_when_not_detected() -> None:
    event = _parse(json.dumps({"event": "transcript.final", "text": "Hello."}))
    assert isinstance(event, TranscriptEvent)
    assert event.language_code is None
    assert event.language_probability is None


class _FakeWebSocket:
    def __init__(self) -> None:
        self.sent_json: list[dict] = []

    async def send_json(self, payload: dict) -> None:
        self.sent_json.append(payload)


class _FakeUpstreamWs:
    def __init__(self) -> None:
        self.sent: list[str] = []

    async def send(self, payload: str) -> None:
        self.sent.append(payload)

    async def close(self) -> None:
        return None

    def __aiter__(self):
        return self._iter()

    async def _iter(self):
        if False:
            yield ""


def _run_control_message(payload: dict) -> tuple[list[dict], list[dict]]:
    async def run() -> tuple[list[dict], list[dict]]:
        async def noop_emit(event) -> None:
            return None

        proxy = sarvam_client.SaarasRealtimeProxy(api_key="test-key", emit_event=noop_emit)
        upstream = _FakeUpstreamWs()
        proxy._ws = upstream
        browser = _FakeWebSocket()
        await backend_main._handle_control_message(
            browser,  # type: ignore[arg-type]
            proxy,
            json.dumps(payload),
            {"last_keyterms_update_at": None},
        )
        return [json.loads(p) for p in upstream.sent], browser.sent_json

    return asyncio.run(run())


def test_handle_control_message_forwards_exact_config_update_frame() -> None:
    upstream_frames, browser_events = _run_control_message(
        {"type": "update_stt_config", "language_code": "od-IN", "mode": "transcribe"}
    )
    assert upstream_frames == [
        {"event": "config.update", "language_code": "or-IN", "mode": "transcribe"}
    ]
    assert browser_events == []


def test_handle_control_message_forwards_auto_lid_reset() -> None:
    upstream_frames, browser_events = _run_control_message(
        {"type": "update_stt_config", "language_code": "auto"}
    )
    assert upstream_frames == [{"event": "config.update", "language_code": "auto"}]
    assert browser_events == []


def test_handle_control_message_rejects_invalid_stt_config() -> None:
    upstream_frames, browser_events = _run_control_message(
        {"type": "update_stt_config", "mode": "translate"}
    )
    assert upstream_frames == []
    assert len(browser_events) == 1
    assert browser_events[0]["type"] == "error"
    assert browser_events[0]["code"] == "invalid_stt_config"
    assert isinstance(
        ErrorEvent.model_validate(browser_events[0]),
        ErrorEvent,
    )


def test_marathi_close_prompt_contains_only_devanagari_letters() -> None:
    marathi = backend_main.CLOSE_CONFIRM_PROMPTS["mr-IN"]
    letters = [ch for ch in marathi if ch.isalpha()]
    assert letters, "Marathi prompt must contain alphabetic characters"
    for ch in letters:
        assert "\u0900" <= ch <= "\u097F", (
            f"Non-Devanagari letter {ch!r} (U+{ord(ch):04X}) in Marathi prompt {marathi!r}"
        )
