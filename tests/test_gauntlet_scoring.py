import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))
import dialect_gauntlet as gauntlet  # noqa: E402

CASES = json.loads((Path(__file__).parent.parent / "scripts" / "gauntlet_cases.json").read_text())


def test_gauntlet_has_30_text_and_10_voice_cases():
    assert len(CASES["text"]) == 30
    assert len(CASES["voice"]) == 10


def test_every_expected_intent_is_in_the_closed_set():
    valid = set(CASES["intents"])
    for case in CASES["text"] + CASES["voice"]:
        assert case["expected_intent"] in valid, case["id"]


def test_stub_classifier_meets_the_gate_on_its_own_data():
    # sanity check on the harness's scoring, not a claim the stub == Gemma 4.
    correct, results = gauntlet.run_text_gauntlet(CASES["text"], gauntlet.stub_classify)
    assert correct >= 27, [r for r in results if not r["correct"]]


def test_run_text_gauntlet_scoring_is_exact_match():
    cases = [{"id": "x", "message": "hi", "expected_intent": "chitchat"}]
    correct, results = gauntlet.run_text_gauntlet(cases, lambda m: "chitchat")
    assert correct == 1 and results[0]["correct"] is True

    correct, results = gauntlet.run_text_gauntlet(cases, lambda m: "book_new")
    assert correct == 0 and results[0]["correct"] is False


def test_voice_gauntlet_skips_missing_recordings_instead_of_guessing():
    cases = [{"id": "v99", "audio_file": "does-not-exist.wav", "expected_transcript": "x", "expected_intent": "chitchat"}]
    results = gauntlet.run_voice_gauntlet(cases, transcribe=lambda p: "should not be called")
    assert results[0]["status"] == "SKIPPED (recording not found)"


def test_voice_gauntlet_flags_low_overlap_transcripts_for_review():
    cases = [{
        "id": "v01", "audio_file": "v01.wav",
        "expected_transcript": "بدي احجز موعد بكرا الساعة عشرة", "expected_intent": "book_new",
    }]
    (gauntlet.VOICE_DIR / "v01.wav").write_bytes(b"fake-audio")
    try:
        results = gauntlet.run_voice_gauntlet(cases, transcribe=lambda p: "كلام مختلف تماما")
        assert results[0]["status"] == "review needed"
    finally:
        (gauntlet.VOICE_DIR / "v01.wav").unlink()


def test_main_dry_run_exits_zero_when_gate_passes(capsys):
    rc = gauntlet.main(["--dry-run"])
    out = capsys.readouterr().out
    assert "TEXT GAUNTLET" in out
    assert rc == 0
