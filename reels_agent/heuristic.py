"""Planner without AI: jump-cut silences, alternate punch-ins, auto captions.

Used with --no-ai and as a starting point the agent can see.
"""

from __future__ import annotations

from .edl import Captions, EditPlan, Segment, Title
from .media import MediaInfo


def speech_ranges(info: MediaInfo, pad: float = 0.08, min_keep: float = 0.3,
                  merge_gap: float = 0.25) -> list[tuple[float, float]]:
    """Complement of silences, padded so words are not clipped."""
    if not info.has_audio or not info.silences:
        return [(0.0, info.duration)]
    ranges, cur = [], 0.0
    for s, e in info.silences:
        if s > cur:
            ranges.append((cur, s))
        cur = e
    if cur < info.duration:
        ranges.append((cur, info.duration))

    padded = [(max(0.0, a - pad), min(info.duration, b + pad)) for a, b in ranges]
    merged: list[tuple[float, float]] = []
    for a, b in padded:
        if merged and a - merged[-1][1] < merge_gap:
            merged[-1] = (merged[-1][0], b)
        else:
            merged.append((a, b))
    return [(round(a, 3), round(b, 3)) for a, b in merged if b - a >= min_keep]


def plan(infos: list[MediaInfo], max_duration: float = 60.0,
         hook_title: str | None = None) -> EditPlan:
    segments: list[Segment] = []
    total = 0.0
    for idx, info in enumerate(infos):
        w, h = info.display_size
        framing = "blur" if w / h > 1.5 and not info.has_audio else "crop"
        for n, (a, b) in enumerate(speech_ranges(info)):
            if total >= max_duration:
                break
            b = min(b, a + (max_duration - total))
            segments.append(Segment(
                source=idx, start=a, end=b, framing=framing,
                zoom=1.12 if n % 2 else 1.0, note="speech (silence removed)",
            ))
            total += b - a
    titles = [Title(text=hook_title, start=0.0, end=min(3.0, total))] if hook_title else []
    return EditPlan(segments=segments, captions=Captions(), titles=titles)
