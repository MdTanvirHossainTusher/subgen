"""Utilities for building SRT subtitle files from timed transcript segments."""
from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass
class Segment:
    """One subtitle cue. Times are in seconds from the start of the video."""

    start: float
    end: float
    text: str

    def shifted(self, offset: float) -> "Segment":
        return Segment(self.start + offset, self.end + offset, self.text)


def format_timestamp(seconds: float) -> str:
    """Format seconds as an SRT timestamp: HH:MM:SS,mmm."""
    if seconds < 0:
        seconds = 0.0
    total_ms = int(round(seconds * 1000))
    ms = total_ms % 1000
    total_s = total_ms // 1000
    s = total_s % 60
    m = (total_s // 60) % 60
    h = total_s // 3600
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def clean_text(text: str) -> str:
    """Normalize whitespace and strip characters that break SRT parsing."""
    text = " ".join(text.split())
    return text.strip()


def wrap_lines(text: str, max_chars: int = 42, max_lines: int = 2) -> str:
    """Wrap subtitle text to at most `max_lines` lines of ~`max_chars` chars."""
    words = text.split()
    lines: list[list[str]] = [[]]
    for word in words:
        current = lines[-1]
        candidate = " ".join(current + [word])
        if current and len(candidate) > max_chars:
            lines.append([word])
        else:
            current.append(word)
    rendered = [" ".join(line) for line in lines if line]
    if len(rendered) > max_lines:
        head = rendered[: max_lines - 1]
        tail = " ".join(rendered[max_lines - 1 :])
        rendered = head + [tail]
    return "\n".join(rendered)


def sanitize_segments(
    segments: list[Segment],
    min_duration: float = 0.3,
    max_duration: float = 8.0,
) -> list[Segment]:
    """Sort, de-overlap, drop empties, and clamp durations."""
    cleaned: list[Segment] = []
    for seg in sorted(segments, key=lambda s: (s.start, s.end)):
        text = clean_text(seg.text)
        if not text:
            continue
        start, end = float(seg.start), float(seg.end)
        if end <= start:
            end = start + min_duration
        if end - start > max_duration:
            end = start + max_duration
        if cleaned and start < cleaned[-1].end:
            start = cleaned[-1].end
            if end <= start:
                end = start + min_duration
        cleaned.append(Segment(start, end, text))
    return cleaned


def _parse_timestamp(ts: str) -> float:
    h, m, rest = ts.split(":")
    s, ms = rest.split(",")
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000


def from_srt(content: str) -> list[Segment]:
    """Parse SRT file content back into a Segment list."""
    segments: list[Segment] = []
    pattern = re.compile(
        r"\d+\n(\d{2}:\d{2}:\d{2},\d{3}) --> (\d{2}:\d{2}:\d{2},\d{3})\n([\s\S]*?)(?=\n\n|\Z)",
        re.MULTILINE,
    )
    for m in pattern.finditer(content):
        text = m.group(3).strip()
        if text:
            segments.append(Segment(_parse_timestamp(m.group(1)), _parse_timestamp(m.group(2)), text))
    return segments


def to_srt(segments: list[Segment]) -> str:
    """Serialize segments to SRT file content."""
    blocks: list[str] = []
    for i, seg in enumerate(sanitize_segments(segments), start=1):
        blocks.append(
            f"{i}\n"
            f"{format_timestamp(seg.start)} --> {format_timestamp(seg.end)}\n"
            f"{wrap_lines(seg.text)}\n"
        )
    return "\n".join(blocks)
