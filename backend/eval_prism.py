"""40-line automated intent evaluation suite for Sarvam Prism (`sarvam-prism`).

Usage:
    cd backend
    .\\.venv\\Scripts\\python.exe eval_prism.py             # live eval if SARVAM_API_KEY set, else dry-run check
    .\\.venv\\Scripts\\python.exe eval_prism.py --dry-run   # offline schema, dataset & threshold tests only
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from dataclasses import dataclass

from sarvam_client import (
    ALLOWED_INTENTS,
    SUPPORTED_LANGUAGE_CRITERIA,
    build_prism_intent_payload,
    classify_intent,
    load_settings,
    parse_prism_intent_response,
)
from schemas import AppStateName, IntentName, TargetLanguage

DEFAULT_CHARACTERS: list[tuple[str, str]] = [
    ("c1", "Ravi"),
    ("c2", "Meera"),
    ("c3", "Dadaji"),
]


@dataclass(frozen=True)
class EvalCase:
    case_id: int
    language_tag: str
    current_sentence: str
    previous_two: tuple[str, ...]
    pause_ms: int
    app_state: AppStateName
    expected_intent: IntentName
    expected_language: TargetLanguage | None = None
    adversarial: bool = False


EVAL_CASES: tuple[EvalCase, ...] = (
    # ---- Adversarial story dialogue (MUST classify as `story`) ----
    EvalCase(1, "EN", '"Explain yourself!" said Ravi.', ("The lamp flickered.", "A silence fell across the veranda."), 400, "READING", "story", adversarial=True),
    EvalCase(2, "EN", '"Explain in English," she whispered.', ("He held up the torn letter.",), 350, "READING", "story", adversarial=True),
    EvalCase(3, "Hinglish", '"Bas aaj ke liye itna," kaha dadaji ne.', ("Sab bachche chupchap baith gaye.", "Raat gehri ho chuki thi."), 450, "READING", "story", adversarial=True),
    EvalCase(4, "EN", '"Stop!" cried Meera as the train pulled away.', ("The whistle echoed down the platform.",), 300, "READING", "story", adversarial=True),
    EvalCase(5, "EN", '"Wait a minute, who is this stranger?" asked the guard.', ("Footsteps stopped behind the wooden gate.",), 400, "READING", "story", adversarial=True),
    EvalCase(6, "Hinglish", '"Ruko," usne dheere se kaha.', ("Meera darwaze tak pahunch chuki thi.",), 350, "READING", "story", adversarial=True),
    EvalCase(7, "EN", '"My name is not Ravi, it is Shyam," the boy lied.', ("The constable frowned at him.",), 400, "READING", "story", adversarial=True),
    EvalCase(8, "MR", '"इथे थांबा," म्हातारा म्हणाला.', ("पाऊस जोरात सुरू होता.",), 450, "READING", "story", adversarial=True),
    EvalCase(9, "HI", '"तुम कौन हो?" राजा ने सैनिक से पूछा।', ("महल के बाहर शोर सुनाई दिया।",), 400, "READING", "story", adversarial=True),
    EvalCase(10, "EN", "She promised to close the old bookshop before monsoon.", ("The dusty shelves smelled of rain.",), 600, "READING", "story", adversarial=True),
    # ---- Ordinary narrative prose (`story`) ----
    EvalCase(11, "EN", "Ravi walked toward the river bank with a lantern.", ("The village grew quiet.",), 700, "READING", "story"),
    EvalCase(12, "HI", "राजा जंगलात नाही, तो नदीकाठी गेला.", ("अंधार पडू लागला होता.",), 650, "READING", "story"),
    EvalCase(13, "MR", "मीराने खिडकी उघडली आणि बाहेर पाहिलं.", ("गार वारा सुटला होता.",), 600, "READING", "story"),
    # ---- Explain requests (`explain`) ----
    EvalCase(14, "EN", "Wait, what just happened?", ("Ravi dropped the brass key into the well.",), 1800, "READING", "explain"),
    EvalCase(15, "Hinglish", "Ek minute, yeh scene samajh nahi aaya, batao kya hua?", ("Meera ne chitthi chhupa di.",), 2100, "READING", "explain"),
    EvalCase(16, "HI", "अभी क्या हुआ, थोड़ा आसान भाषा में समझाओ।", ("सारे लोग हॉल छोड़कर चले गए।",), 1900, "READING", "explain"),
    EvalCase(17, "MR", "काय झालं आत्ता? जरा सोप्या भाषेत सांग.", ("रवीने दार बंद केले.",), 2000, "READING", "explain"),
    EvalCase(18, "EN", "Panna, can you summarize what we read so far?", ("They crossed the wooden bridge before dawn.",), 2200, "READING", "explain"),
    # ---- Change language requests (`change_language`) ----
    EvalCase(19, "Hinglish", "Tamil mein batao.", ("Ravi dropped the brass key.",), 1700, "READING", "change_language", expected_language="ta-IN"),
    EvalCase(20, "EN", "Please explain in Marathi from now on.", ("The garden was locked.",), 1900, "READING", "change_language", expected_language="mr-IN"),
    EvalCase(21, "HI", "इसे बंगाली में समझाओ।", ("ट्रेन स्टेशन से निकल गई।",), 1600, "READING", "change_language", expected_language="bn-IN"),
    EvalCase(22, "Hinglish", "Panna, Telugu lo cheppu.", ("Meera ne chabi uthai.",), 1750, "READING", "change_language", expected_language="te-IN"),
    EvalCase(23, "Hinglish", "Odia mein samjhao na.", ("Dadaji muskuraye.",), 1650, "READING", "change_language", expected_language="od-IN"),
    EvalCase(24, "EN", "Switch explanation to English please.", ("The sky turned amber.",), 1500, "READING", "change_language", expected_language="en-IN"),
    EvalCase(25, "Hinglish", "French mein batao.", ("The letter stayed unopened.",), 1700, "READING", "change_language", expected_language="unsupported"),
    # ---- Who is requests (`who_is`) ----
    EvalCase(26, "Hinglish", "Yeh Ravi kaun hai?", ("Ravi picked up the blue umbrella.",), 1800, "READING", "who_is"),
    EvalCase(27, "EN", "Who is Meera again?", ("Meera warned them about the tide.",), 1600, "READING", "who_is"),
    EvalCase(28, "MR", "हा दादाजी कोण आहेत?", ("दादाजींनी जुने घड्याळ दिले.",), 1900, "READING", "who_is"),
    EvalCase(29, "HI", "पन्ना, मीरा इस कहानी में कौन है?", ("मीरा बाज़ार की ओर चल पड़ी।",), 1700, "READING", "who_is"),
    # ---- Name corrections (`fix_name`) ----
    EvalCase(30, "EN", "It's Raavi, not Ravi.", ("Ravi opened the gate.",), 2000, "READING", "fix_name"),
    EvalCase(31, "Hinglish", "Naam galat hai, Ravi nahi Raavi likho.", ("Ravi ne chai mangwayi.",), 1850, "READING", "fix_name"),
    EvalCase(32, "MR", "मीरा नाही, तिचं नाव मीना आहे.", ("मीरा घरात आली.",), 1750, "READING", "fix_name"),
    # ---- Pause requests (`pause`) ----
    EvalCase(33, "Hinglish", "Ek minute, ruko.", ("The wind shook the windows.",), 1600, "READING", "pause"),
    EvalCase(34, "EN", "Hold on, pause for a second.", ("They climbed the narrow stairs.",), 1500, "READING", "pause"),
    EvalCase(35, "MR", "एक मिनिट थांब, मला पाणी प्यायचं आहे.", ("त्यांनी नदी ओलांडली.",), 1700, "READING", "pause"),
    # ---- Resume requests (`resume`) ----
    EvalCase(36, "Hinglish", "Chalo, aage padhte hain.", ("The wind shook the windows.",), 4500, "PAUSED", "resume"),
    EvalCase(37, "EN", "Okay, let's continue reading.", ("They climbed the narrow stairs.",), 5000, "PAUSED", "resume"),
    EvalCase(38, "MR", "चला, पुढे वाचूया.", ("त्यांनी नदी ओलांडली.",), 4200, "PAUSED", "resume"),
    # ---- Close requests (`close`) ----
    EvalCase(39, "Hinglish", "Bas, aaj ke liye itna.", ("The stars appeared above the hill.",), 2400, "READING", "close"),
    EvalCase(40, "EN", "Close the book, I am done for today.", ("The lantern went out slowly.",), 2600, "READING", "close"),
    # ---- Word meaning requests (`define_word`) ----
    EvalCase(41, "Hinglish", "Lantern ka matlab kya hai?", ("Ravi held a small lantern in the fog.",), 1700, "READING", "define_word"),
)


def run_dry_run_checks(threshold: float) -> int:
    """Verify dataset integrity, strict Prism payloads, and threshold fallback logic offline."""
    print(f"DRY RUN — Dataset & Prism Schema Verification (threshold={threshold:.2f})")
    assert len(EVAL_CASES) == 41, f"Expected 41 eval cases, got {len(EVAL_CASES)}"

    seen_sentences = {case.current_sentence for case in EVAL_CASES}
    assert len(seen_sentences) == 41, "All 41 eval sentences must be unique"

    represented = {case.expected_intent for case in EVAL_CASES}
    assert represented == set(ALLOWED_INTENTS), f"Missing intents: {set(ALLOWED_INTENTS) - represented}"

    adversarial_cases = [case for case in EVAL_CASES if case.adversarial]
    assert len(adversarial_cases) >= 8, "Expected at least 8 adversarial dialogue cases"
    assert all(case.expected_intent == "story" for case in adversarial_cases)

    allowed_question_keys = {"type", "instructions", "criteria"}
    for case in EVAL_CASES:
        payload = build_prism_intent_payload(
            current_sentence=case.current_sentence,
            previous_two_sentences=list(case.previous_two),
            pause_ms=case.pause_ms,
            app_state=case.app_state,
            character_options=DEFAULT_CHARACTERS,
        )
        assert payload["model"] == "sarvam-prism"
        for q_id, question in payload["questions"].items():
            extra_keys = set(question.keys()) - allowed_question_keys
            assert not extra_keys, f"Forbidden Prism keys in {q_id}: {extra_keys}"
            assert question["type"] == "choice"
            assert 2 <= len(question["criteria"]) <= 255
        assert set(payload["questions"]["intent"]["criteria"].keys()) == set(ALLOWED_INTENTS)
        assert set(payload["questions"]["target_language"]["criteria"].keys()) == set(
            SUPPORTED_LANGUAGE_CRITERIA.keys()
        )
        assert "od-IN" in payload["questions"]["target_language"]["criteria"]
        assert "or-IN" not in payload["questions"]["target_language"]["criteria"]

    # Verify threshold fallback turns low-confidence close into story (zero false closes).
    low_close = parse_prism_intent_response(
        {
            "answers": {
                "intent": {
                    "type": "choice",
                    "choice": "close",
                    "confidence": 0.62,
                    "probabilities": {"close": 0.62, "story": 0.38},
                },
                "target_language": {
                    "type": "choice",
                    "choice": "unsupported",
                    "confidence": 0.9,
                    "probabilities": {"unsupported": 0.9},
                },
            }
        },
        current_sentence="Bas aaj ke liye itna, kaha dadaji ne.",
        threshold=threshold,
        character_options=DEFAULT_CHARACTERS,
    )
    assert low_close.intent == "story" and low_close.used_fallback is True

    # Verify high-confidence change_language extracts od-IN cleanly.
    odia_switch = parse_prism_intent_response(
        {
            "answers": {
                "intent": {
                    "type": "choice",
                    "choice": "change_language",
                    "confidence": 0.93,
                    "probabilities": {"change_language": 0.93, "story": 0.07},
                },
                "target_language": {
                    "type": "choice",
                    "choice": "od-IN",
                    "confidence": 0.95,
                    "probabilities": {"od-IN": 0.95, "unsupported": 0.05},
                },
            }
        },
        current_sentence="Odia mein samjhao na.",
        threshold=threshold,
        character_options=DEFAULT_CHARACTERS,
    )
    assert odia_switch.intent == "change_language" and odia_switch.target_language == "od-IN"

    counts = {intent: sum(1 for c in EVAL_CASES if c.expected_intent == intent) for intent in ALLOWED_INTENTS}
    print(f"Dataset OK: {len(EVAL_CASES)} unique cases, {len(adversarial_cases)} adversarial story cases")
    print(f"Intent distribution: {counts}")
    print("Prism payload schema checks: PASS (no unknown keys, od-IN verified, 8 strict intents)")
    print("Threshold fallback checks: PASS (low-confidence close -> story, high-conf Odia -> od-IN)")
    print("NOTE: Live Sarvam Prism accuracy was NOT measured (dry-run mode).")
    return 0


async def run_live_eval(api_key: str, model: str, threshold: float) -> int:
    print(f"LIVE EVAL — sarvam-prism (model={model}, threshold={threshold:.2f}, cases={len(EVAL_CASES)})")
    print(f"{'ID':>2} {'RES':<4} {'LANG':<8} {'EXP':<15} {'PRED':<15} {'CONF':>5} {'FB':<3} NOTE")
    print("-" * 92)

    correct = 0
    false_closes = 0
    adversarial_total = 0
    adversarial_ok = 0
    conf_by_lang: dict[str, list[float]] = {}

    for case in EVAL_CASES:
        result = await classify_intent(
            api_key=api_key,
            current_sentence=case.current_sentence,
            previous_two_sentences=list(case.previous_two),
            pause_ms=case.pause_ms,
            app_state=case.app_state,
            character_options=DEFAULT_CHARACTERS,
            threshold=threshold,
            model=model,
        )
        intent_ok = result.intent == case.expected_intent
        lang_ok = (
            case.expected_language is None
            or result.target_language == case.expected_language
        )
        passed = intent_ok and lang_ok
        if passed:
            correct += 1
        if case.expected_intent != "close" and result.intent == "close":
            false_closes += 1
        if case.adversarial:
            adversarial_total += 1
            if intent_ok:
                adversarial_ok += 1
        conf_by_lang.setdefault(case.language_tag, []).append(result.confidence)

        note = ""
        if case.expected_language is not None:
            note = f"lang={result.target_language} (exp {case.expected_language})"
        elif case.adversarial:
            note = "adversarial"
        elif result.target_character:
            note = f"char={result.target_character}"

        res_tag = "PASS" if passed else "FAIL"
        fb_tag = "Y" if result.used_fallback else "-"
        print(
            f"{case.case_id:>2} {res_tag:<4} {case.language_tag:<8} "
            f"{case.expected_intent:<15} {result.intent:<15} {result.confidence:>5.2f} {fb_tag:<3} {note}"
        )

    print("-" * 92)
    print(f"Overall accuracy: {correct}/{len(EVAL_CASES)} (target >= 36/{len(EVAL_CASES)})")
    print(f"Adversarial story accuracy: {adversarial_ok}/{adversarial_total}")
    print(f"False closes: {false_closes} (target == 0)")
    print("Confidence distribution by language tag:")
    for lang_tag in sorted(conf_by_lang):
        vals = conf_by_lang[lang_tag]
        avg = sum(vals) / len(vals)
        print(f"  {lang_tag:<8} n={len(vals):>2} avg={avg:.2f} min={min(vals):.2f} max={max(vals):.2f}")

    return 0 if correct >= 36 and false_closes == 0 else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate Panna 40-line Sarvam Prism intent benchmark.")
    parser.add_argument("--dry-run", action="store_true", help="Run offline dataset/schema checks only.")
    args = parser.parse_args()

    settings = load_settings()
    if args.dry_run or not settings.has_api_key or settings.sarvam_api_key is None:
        if not args.dry_run:
            print("SARVAM_API_KEY not found in backend/.env — falling back to --dry-run checks.")
        return run_dry_run_checks(settings.intent_confidence_threshold)

    try:
        return asyncio.run(
            run_live_eval(
                api_key=settings.sarvam_api_key,
                model=settings.sarvam_prism_model,
                threshold=settings.intent_confidence_threshold,
            )
        )
    except Exception as exc:  # noqa: BLE001 - CLI top-level error boundary
        print(f"ERROR during live eval: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
