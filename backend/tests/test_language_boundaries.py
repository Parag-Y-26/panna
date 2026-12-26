"""Language/script boundary invariants: Odia BCP-47 mapping and prompt script purity."""

from __future__ import annotations

import re
import unicodedata

import main as backend_main
import sarvam_client
from schemas import KeytermsControl, TranscriptEvent

EXPECTED_SCRIPT_BY_LANG = {
    "hi-IN": "DEVANAGARI",
    "bn-IN": "BENGALI",
    "gu-IN": "GUJARATI",
    "kn-IN": "KANNADA",
    "ml-IN": "MALAYALAM",
    "mr-IN": "DEVANAGARI",
    "od-IN": "ORIYA",
    "pa-IN": "GURMUKHI",
    "ta-IN": "TAMIL",
    "te-IN": "TELUGU",
    "en-IN": "LATIN",
}


def _scripts_in(text: str) -> set[str]:
    scripts: set[str] = set()
    for char in text:
        if not char.isalpha():
            continue
        name = unicodedata.name(char, "")
        scripts.add(name.split(" ", 1)[0])
    return scripts


def test_close_confirm_prompts_are_script_pure() -> None:
    prompts = backend_main.CLOSE_CONFIRM_PROMPTS
    assert set(prompts) == set(EXPECTED_SCRIPT_BY_LANG)
    for lang, text in prompts.items():
        scripts = _scripts_in(text)
        assert scripts == {EXPECTED_SCRIPT_BY_LANG[lang]}, (
            f"{lang} prompt mixes scripts: {scripts} in {text!r}"
        )


def test_marathi_close_prompt_uses_pure_devanagari() -> None:
    marathi = backend_main.CLOSE_CONFIRM_PROMPTS["mr-IN"]
    assert marathi == "आजसाठी पुस्तक बंद करूया का?"
    assert not re.search(r"[\u0980-\u09FF]", marathi)


def test_outbound_stt_language_code_maps_odia_to_or_in() -> None:
    assert sarvam_client.normalize_outbound_stt_lang_code("od-IN") == "or-IN"
    assert sarvam_client.normalize_outbound_stt_lang_code("or-IN") == "or-IN"
    assert sarvam_client.normalize_outbound_stt_lang_code("hi-IN") == "hi-IN"
    assert sarvam_client.normalize_outbound_stt_lang_code(None) == "auto"
    assert sarvam_client.normalize_outbound_stt_lang_code("") == "auto"


def test_build_saaras_ws_url_never_sends_od_in() -> None:
    url = sarvam_client.build_saaras_ws_url(language_code="od-IN")
    assert "language_code=or-IN" in url
    assert "language_code=od-IN" not in url


def test_inbound_stt_language_code_maps_or_in_to_od_in() -> None:
    assert sarvam_client.normalize_inbound_stt_lang_code("or-IN") == "od-IN"
    assert sarvam_client.normalize_inbound_stt_lang_code("od-IN") == "od-IN"
    assert sarvam_client.normalize_inbound_stt_lang_code("hi-IN") == "hi-IN"
    assert sarvam_client.normalize_inbound_stt_lang_code(None) is None
    assert sarvam_client.normalize_inbound_stt_lang_code("") is None


def test_parse_upstream_event_normalizes_detected_odia_language() -> None:
    event, _ = sarvam_client.parse_upstream_event(
        '{"event":"transcript.final","text":"ନମସ୍କାର","language":"or-IN","language_confidence":0.93}',
        last_final_monotonic=None,
        now_monotonic=1.0,
    )
    assert isinstance(event, TranscriptEvent)
    assert event.language_code == "od-IN"
    assert event.language_probability == 0.93


def test_parse_upstream_event_accepts_language_code_field() -> None:
    event, _ = sarvam_client.parse_upstream_event(
        '{"event":"transcript.partial","text":"ନମ","language_code":"or-IN","language_probability":0.81}',
        last_final_monotonic=None,
        now_monotonic=1.0,
    )
    assert isinstance(event, TranscriptEvent)
    assert event.language_code == "od-IN"
    assert event.language_probability == 0.81


def test_control_frames_accept_optional_language_code() -> None:
    init = backend_main.InitControl.model_validate(
        {"type": "init", "session_id": "a" * 16, "language_code": "od-IN", "mode": "codemix"}
    )
    assert init.language_code == "od-IN"
    assert init.mode == "codemix"
    update = KeytermsControl.model_validate(
        {"type": "update_keyterms", "keyterms": ["Ravi"], "language_code": "od-IN"}
    )
    assert update.language_code == "od-IN"
    config = backend_main.SttConfigControl.model_validate(
        {"type": "update_stt_config", "language_code": "auto", "mode": "transcribe"}
    )
    assert config.language_code == "auto"
    assert config.mode == "transcribe"


def test_build_saaras_ws_url_accepts_mode() -> None:
    url = sarvam_client.build_saaras_ws_url(language_code="od-IN", mode="transcribe")
    assert "language_code=or-IN" in url
    assert "mode=transcribe" in url


def test_prism_payload_forwards_detected_language_and_probability() -> None:
    payload = sarvam_client.build_prism_intent_payload(
        current_sentence="Wait, what happened?",
        previous_two_sentences=[],
        pause_ms=0,
        app_state="READING",
        detected_language="or-IN",
        language_probability=0.88,
    )
    assert payload["state"]["detected_language"] == "od-IN"
    assert payload["state"]["language_probability"] == 0.88


def test_prism_payload_omits_detected_language_when_absent() -> None:
    payload = sarvam_client.build_prism_intent_payload(
        current_sentence="Wait, what happened?",
        previous_two_sentences=[],
        pause_ms=0,
        app_state="READING",
    )
    assert "detected_language" not in payload["state"]
    assert "language_probability" not in payload["state"]


def test_intent_request_accepts_detected_language_fields() -> None:
    request = backend_main.IntentRequest.model_validate(
        {
            "session_id": "a" * 16,
            "current_sentence": "Wait, what happened?",
            "detected_language": "mr-IN",
            "language_probability": 0.91,
        }
    )
    assert request.detected_language == "mr-IN"
    assert request.language_probability == 0.91


def test_update_config_emits_config_update_frame() -> None:
    import asyncio
    import json

    class _FakeWs:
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

    async def run() -> list[dict]:
        async def noop_emit(event) -> None:
            return None

        proxy = sarvam_client.SaarasRealtimeProxy(api_key="test-key", emit_event=noop_emit)
        fake_ws = _FakeWs()
        proxy._ws = fake_ws
        ok = await proxy.update_config(language_code="od-IN", mode="transcribe")
        assert ok is True
        return [json.loads(p) for p in fake_ws.sent]

    frames = asyncio.run(run())
    assert frames == [
        {"event": "config.update", "language_code": "or-IN", "mode": "transcribe"}
    ]
