import json

import pytest

from app.audio import plan_chunks
from app.engines.gemini import GeminiError, parse_gemini_segments
from app.srt import Segment, format_timestamp, sanitize_segments, to_srt, wrap_lines


def test_format_timestamp():
    assert format_timestamp(0) == "00:00:00,000"
    assert format_timestamp(3661.5) == "01:01:01,500"
    assert format_timestamp(7325.042) == "02:02:05,042"
    assert format_timestamp(-5) == "00:00:00,000"


def test_wrap_lines_limits_to_two_lines():
    text = "one two three four five six seven eight nine ten " * 3
    wrapped = wrap_lines(text.strip(), max_chars=20, max_lines=2)
    assert wrapped.count("\n") == 1


def test_sanitize_fixes_overlap_and_order():
    segs = [
        Segment(5.0, 4.0, "backwards"),
        Segment(0.0, 3.0, "first"),
        Segment(2.0, 6.0, "overlaps"),
        Segment(7.0, 8.0, "   "),  # dropped: empty
    ]
    out = sanitize_segments(segs)
    assert [s.text for s in out] == ["first", "overlaps", "backwards"]
    for a, b in zip(out, out[1:]):
        assert b.start >= a.end
    for s in out:
        assert s.end > s.start


def test_to_srt_structure():
    srt = to_srt([Segment(0, 2, "Hello there."), Segment(2.5, 5, "General Kenobi.")])
    blocks = srt.strip().split("\n\n")
    assert len(blocks) == 2
    assert blocks[0].splitlines()[0] == "1"
    assert "00:00:00,000 --> 00:00:02,000" in blocks[0]
    assert "General Kenobi." in blocks[1]


def test_plan_chunks_covers_full_duration():
    plans = plan_chunks(125.0, 60.0)
    assert len(plans) == 3
    assert plans[0] == (0.0, 60.0)
    assert plans[-1][0] == 120.0
    assert sum(d for _, d in plans) == pytest.approx(125.0)
    assert plan_chunks(0, 60) == []


def _gemini_payload(text: str) -> dict:
    return {"candidates": [{"content": {"parts": [{"text": text}]}}]}


def test_parse_gemini_segments_plain_json():
    text = json.dumps([
        {"start": 0.0, "end": 2.5, "text": "Hello world"},
        {"start": 3.0, "end": 5.0, "text": "Second line"},
    ])
    segs = parse_gemini_segments(_gemini_payload(text), chunk_duration=60)
    assert len(segs) == 2
    assert segs[0].text == "Hello world"


def test_parse_gemini_segments_with_code_fences_and_junk():
    text = 'Here you go:\n```json\n[{"start": 1, "end": 2, "text": "ok"}]\n```'
    segs = parse_gemini_segments(_gemini_payload(text), chunk_duration=60)
    assert len(segs) == 1 and segs[0].text == "ok"


def test_parse_gemini_segments_skips_bad_items_and_clamps():
    text = json.dumps([
        {"start": 0, "end": 500, "text": "clamped"},   # end clamped to chunk
        {"start": 5, "end": 4, "text": "inverted"},     # dropped
        {"text": "no times"},                            # dropped
        "not a dict",                                    # dropped
    ])
    segs = parse_gemini_segments(_gemini_payload(text), chunk_duration=30)
    assert len(segs) == 1
    assert segs[0].end <= 32.0


def test_parse_gemini_segments_no_speech_returns_empty():
    assert parse_gemini_segments(_gemini_payload("[]"), 60) == []


def test_parse_gemini_bad_shape_raises():
    with pytest.raises(GeminiError):
        parse_gemini_segments({"weird": True}, 60)
