#!/usr/bin/env python3
"""Phase 0 dialect gauntlet (§16): hit Gemma 4 12B (then 26B if it fails)
with 30 Jordanian-ammiya/English intent-classification messages and 10
voice notes. Gate: >=27/30 text intents correct, and usable voice transcripts.

Usage:
    python3 scripts/dialect_gauntlet.py --dry-run
        Score with a local keyword stub instead of a live endpoint --
        exercises the harness/scoring, NOT a substitute for the real gate.

    GEMMA_BASE_URL=https://... GEMMA_API_KEY=sk-... \\
        python3 scripts/dialect_gauntlet.py --model gemma-4-12b-it
        Run the real gate against an OpenAI-compatible endpoint. Drop
        recordings into scripts/voice_notes/ first (see its README) --
        voice cases without a matching file are reported SKIPPED, never
        silently scored as a pass.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import sys
import urllib.request
from pathlib import Path
from typing import Callable

CASES_FILE = Path(__file__).parent / "gauntlet_cases.json"
VOICE_DIR = Path(__file__).parent / "voice_notes"
GATE_THRESHOLD = 27

INTENTS = [
    "book_new", "check_availability", "cancel_booking", "reschedule_booking",
    "list_bookings", "faq_price", "faq_hours", "faq_location", "faq_policy",
    "faq_general", "escalate_medical", "escalate_human", "chitchat",
]

SYSTEM_PROMPT = (
    "You are an intent classifier for a Jordanian WhatsApp booking assistant. "
    "Messages may be Jordanian Arabic (ammiya) or English. "
    "Reply with EXACTLY ONE of these labels, nothing else:\n" + ", ".join(INTENTS)
)

TRANSCRIBE_PROMPT = "Transcribe this Jordanian Arabic voice note verbatim. Reply with only the transcript."


def _post(base_url: str, api_key: str, payload: dict, timeout: int) -> str:
    req = urllib.request.Request(
        f"{base_url.rstrip('/')}/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = json.loads(resp.read())
    return body["choices"][0]["message"]["content"].strip()


def call_gemma_text(base_url: str, api_key: str, model: str, message: str) -> str:
    payload = {
        "model": model,
        "temperature": 0.2,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": message},
        ],
    }
    return _post(base_url, api_key, payload, timeout=30)


def call_gemma_audio(base_url: str, api_key: str, model: str, audio_path: Path) -> str:
    audio_b64 = base64.b64encode(audio_path.read_bytes()).decode()
    fmt = audio_path.suffix.lstrip(".") or "wav"
    payload = {
        "model": model,
        "temperature": 0.2,
        "messages": [
            {"role": "system", "content": TRANSCRIBE_PROMPT},
            {"role": "user", "content": [
                {"type": "input_audio", "input_audio": {"data": audio_b64, "format": fmt}}
            ]},
        ],
    }
    return _post(base_url, api_key, payload, timeout=60)


def stub_classify(message: str) -> str:
    """Deterministic keyword stub for --dry-run. Exercises the harness and
    scoring without a live endpoint -- not a substitute for the real gauntlet
    (Arabic clitics like 'وينكم' attach pronouns onto the root word, so this
    intentionally does substring matching, not whole-word matching; keywords
    are picked long/specific enough not to false-hit inside unrelated words)."""
    m = message.lower()
    keyword_map = [
        (["الغي", "ابطل", "بطل الحجز", "cancel"], "cancel_booking"),
        (["غيّر", "أجلولي", "تأجيل", "احول موعد", "reschedule"], "reschedule_booking"),
        (["مواعيدي", "my booking", "my appointment"], "list_bookings"),
        (["حدا", "انسان", "موظف", "human", "someone", "person"], "escalate_human"),
        (["بوجعني", "وجع", "طوارئ", "pain", "emergency", "urgent"], "escalate_medical"),
        (["سعر", "أسعار", "اسعار", "price", "cost", "how much"], "faq_price"),
        (["دوام", "أوقات", "فاتحين", "تشتغلوا", "hours", "open", "close"], "faq_hours"),
        (["وينكم", "وين ", "موقع", "تايه", "location", "located", "address"], "faq_location"),
        (["الدفع", "دفع بيكون", "الغاء", "تأخرت", "policy", "cash", "visa"], "faq_policy"),
        (["فاضي", "متاح", "available", "availability"], "check_availability"),
        (["احجز", "ابغى", "بدي موعد", "book"], "book_new"),
        (["مرحبا", "هلا", "شكرا", "hi", "hello"], "chitchat"),
    ]
    for keywords, intent in keyword_map:
        if any(k in m for k in keywords):
            return intent
    return "faq_general"


def run_text_gauntlet(cases: list[dict], classify: Callable[[str], str]) -> tuple[int, list[dict]]:
    results = []
    correct = 0
    for case in cases:
        got = classify(case["message"])
        ok = got == case["expected_intent"]
        correct += int(ok)
        results.append({**case, "got_intent": got, "correct": ok})
    return correct, results


def run_voice_gauntlet(cases: list[dict], transcribe: Callable[[Path], str]) -> list[dict]:
    results = []
    for case in cases:
        audio_path = VOICE_DIR / case["audio_file"]
        if not audio_path.exists():
            results.append({**case, "status": "SKIPPED (recording not found)"})
            continue
        transcript = transcribe(audio_path)
        expected_words = set(case["expected_transcript"].split())
        got_words = set(transcript.split())
        overlap = len(expected_words & got_words) / max(len(expected_words), 1)
        results.append({
            **case,
            "transcript": transcript,
            "word_overlap": round(overlap, 2),
            "status": "usable" if overlap >= 0.5 else "review needed",
        })
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--model", default=os.environ.get("GEMMA_MODEL", "gemma-4-12b-it"))
    parser.add_argument("--dry-run", action="store_true", help="score with a local keyword stub, no network")
    args = parser.parse_args(argv)

    cases = json.loads(CASES_FILE.read_text(encoding="utf-8"))

    base_url = api_key = None
    if args.dry_run:
        classify: Callable[[str], str] = stub_classify
        transcribe = None
    else:
        base_url = os.environ.get("GEMMA_BASE_URL")
        api_key = os.environ.get("GEMMA_API_KEY")
        if not base_url or not api_key:
            print("set GEMMA_BASE_URL and GEMMA_API_KEY, or pass --dry-run", file=sys.stderr)
            return 2
        classify = lambda msg: call_gemma_text(base_url, api_key, args.model, msg)
        transcribe = lambda p: call_gemma_audio(base_url, api_key, args.model, p)

    correct, results = run_text_gauntlet(cases["text"], classify)
    print(f"\nTEXT GAUNTLET ({args.model}): {correct}/{len(cases['text'])} intents correct")
    for r in results:
        if not r["correct"]:
            print(f"  ✗ [{r['id']}] \"{r['message']}\" expected={r['expected_intent']} got={r['got_intent']}")

    gate_passed = correct >= GATE_THRESHOLD
    print(f"gate (>={GATE_THRESHOLD}/{len(cases['text'])}): "
          f"{'PASS' if gate_passed else 'FAIL -- bump to gemma-4-26B-A4B and re-run'}")

    print(f"\nVOICE GAUNTLET: {len(cases['voice'])} cases")
    if args.dry_run:
        print("  (skipped in --dry-run: voice transcription needs a live audio-capable endpoint)")
    else:
        voice_results = run_voice_gauntlet(cases["voice"], transcribe)
        for r in voice_results:
            extra = f" overlap={r['word_overlap']}" if "word_overlap" in r else ""
            print(f"  [{r['id']}] {r['status']}{extra}")

    return 0 if gate_passed else 1


if __name__ == "__main__":
    sys.exit(main())
