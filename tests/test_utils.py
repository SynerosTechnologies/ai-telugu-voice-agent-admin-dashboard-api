"""Unit tests for transcript parsing and DPDP privacy helpers."""

from app.utils.privacy import mask_address, mask_phone
from app.utils.transcript import infer_channel, parse_transcript, transcript_preview


def test_mask_phone_indian_mobile():
    assert mask_phone("+919876543210", enabled=True) == "+91******3210"
    assert mask_phone("+919876543210", enabled=False) == "+919876543210"
    assert mask_phone(None, enabled=True) is None


def test_mask_address():
    assert mask_address("12-3 Main St", enabled=True) == "[redacted — toggle unmask PII to view]"
    assert mask_address("12-3 Main St", enabled=False) == "12-3 Main St"


def test_parse_transcript_speakers_and_multiline():
    raw = "agent: నమస్కారం\ncaller: లడ్డు ధర ఎంత?\nplease tell\nagent: 15 రూపాయలు."
    turns = parse_transcript(raw)
    assert len(turns) == 3
    assert turns[0] == {"index": 1, "speaker": "agent", "text": "నమస్కారం"}
    assert turns[1] == {
        "index": 2,
        "speaker": "caller",
        "text": "లడ్డు ధర ఎంత?\nplease tell",
    }
    assert turns[2] == {"index": 3, "speaker": "agent", "text": "15 రూపాయలు."}


def test_infer_channel():
    assert infer_channel("exotel-abc123", None) == "phone_exotel"
    assert infer_channel("exotel-sim-1", None) == "exotel_sim"
    assert infer_channel("temple-call-sipprod-1", None) == "sip_prod"
    assert infer_channel("call-1", "temple-call-siptest-99") == "sip_test"
    assert infer_channel("call-1", "temple-call-abcdef") == "web_livekit"


def test_transcript_preview_prefers_first_caller_turn():
    raw = "agent: నమస్కారం\ncaller: గుడి ఎప్పుడు తెరుస్తారు?"
    assert transcript_preview(raw) == "గుడి ఎప్పుడు తెరుస్తారు?"
