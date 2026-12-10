import json

import pytest

from app.audio import plan_chunks
from app.engines.gemini import GeminiError, parse_gemini_segments
from app.engines.gemini_transcribe import parse_interaction, words_to_segments
from app.engines.openai_whisper import parse_whisper
from app.security import decrypt_secret, encrypt_secret, password_problems
from app.srt import Segment, format_timestamp, sanitize_segments, to_srt, wrap_lines
from app.storage import check_key, safe_filename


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


def test_parse_gemini_ignores_thought_parts():
    payload = {"candidates": [{"content": {"parts": [
        {"text": "thinking about it", "thought": True},
        {"text": '[{"start": 0, "end": 1, "text": "hi"}]'},
    ]}}]}
    assert [s.text for s in parse_gemini_segments(payload, 60)] == ["hi"]


def test_words_group_into_cues_on_sentence_end_and_pause():
    words = [
        {"type": "word_info", "text": "Hello", "start_offset": "0.100s", "end_offset": "0.400s"},
        {"type": "word_info", "text": "there.", "start_offset": "0.450s", "end_offset": "0.800s"},
        {"type": "word_info", "text": "After", "start_offset": "3.000s", "end_offset": "3.300s"},
        {"type": "word_info", "text": "a", "start_offset": "3.350s", "end_offset": "3.400s"},
        {"type": "word_info", "text": "pause", "start_offset": "3.450s", "end_offset": "3.900s"},
    ]
    segs = words_to_segments(words, 60)
    assert [s.text for s in segs] == ["Hello there.", "After a pause"]
    assert segs[0].start == pytest.approx(0.1)
    assert segs[1].end == pytest.approx(3.9)


def test_parse_interaction_finds_nested_words_and_falls_back_to_text():
    payload = {"status": "completed", "steps": [{"type": "model_output", "content": [{
        "type": "text", "text": "Hi.", "annotations": [
            {"type": "word_info", "text": "Hi.", "start_offset": "1s", "end_offset": "1.5s"}]}]}]}
    assert parse_interaction(payload, 60)[0].text == "Hi."
    no_words = {"status": "completed", "steps": [{"content": [{"type": "text", "text": "Just text"}]}]}
    segs = parse_interaction(no_words, 30)
    assert segs[0].text == "Just text" and segs[0].end == 30


def test_parse_whisper_segments():
    segs = parse_whisper({"segments": [{"start": 0, "end": 2, "text": " hi "}, {"start": 3}]}, 60)
    assert [(s.start, s.end, s.text) for s in segs] == [(0.0, 2.0, "hi")]


@pytest.mark.parametrize("password,ok", [
    ("Short1!", False),
    ("alllowercase1!", False),
    ("ALLUPPERCASE1!", False),
    ("NoDigitsHere!!", False),
    ("NoSpecial12345", False),
    ("Has space 1!Aa", False),
    ("Str0ng!Passw0rd", True),
])
def test_password_policy(password, ok):
    assert (password_problems(password) == []) is ok


def test_password_must_not_contain_email_name():
    assert password_problems("Johnny#2026xx", "johnny@example.com")


def test_secret_roundtrip_and_tamper():
    token = encrypt_secret("AIza-secret")
    assert decrypt_secret(token) == "AIza-secret"
    assert decrypt_secret(token[:-4] + "AAAA") is None


@pytest.mark.parametrize("key", ["../etc/passwd", "a/../../b", "/abs/path", "", "a//b"])
def test_storage_rejects_bad_keys(key):
    with pytest.raises(ValueError):
        check_key(key)


def test_safe_filename():
    assert safe_filename("../../evil<>.mp4") == "evil__.mp4"
    assert safe_filename(r"C:\movies\My Film (2020).mkv") == "My Film (2020).mkv"
    assert safe_filename("") == "video.mp4"


def test_check_response_messages():
    import httpx
    import pytest

    from app.engines.base import EngineError, check_response

    req = httpx.Request("POST", "https://example.com")
    bad_key = httpx.Response(400, request=req, json={"error": {"code": 400, "message": "API key not valid. Please pass a valid API key."}})
    with pytest.raises(EngineError) as exc:
        check_response(bad_key, "Gemini")
    assert exc.value.permanent and "rejected the API key" in str(exc.value) and "{" not in str(exc.value)

    limited = httpx.Response(429, request=req, json={"error": {"message": "Quota exceeded"}})
    with pytest.raises(EngineError) as exc:
        check_response(limited, "OpenAI")
    assert not exc.value.permanent and "Quota exceeded" in str(exc.value)

    check_response(httpx.Response(200, request=req), "Gemini")


def test_database_url_from_postgres_parts():
    from app.settings import Settings

    s = Settings(postgres_host="db", postgres_password="p@ss:w/rd", _env_file=None)
    assert s.database_url == "postgresql+asyncpg://subgen:p%40ss%3Aw%2Frd@db:5432/subgen"
    assert Settings(_env_file=None).database_url.startswith("sqlite")
