"""Edit Decision List: the plan the agent writes and the renderer executes."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal, Optional

from pydantic import BaseModel, Field

from . import specs
from .media import MediaInfo


class Segment(BaseModel):
    """One piece of a source clip placed on the output timeline, in order."""

    source: int = Field(description="Index of the source clip (0-based).")
    start: float = Field(description="Start time in the source, seconds.")
    end: float = Field(description="End time in the source, seconds.")
    framing: Literal["crop", "blur"] = Field(
        "crop",
        description="'crop' fills 9:16 by cropping around focus_x/focus_y (best for people); "
        "'blur' fits the whole frame over a blurred copy (best for screens, wide shots).",
    )
    focus_x: float = Field(0.5, ge=0, le=1, description="Horizontal crop center, 0=left, 1=right.")
    focus_y: float = Field(0.5, ge=0, le=1, description="Vertical crop center, 0=top, 1=bottom.")
    zoom: float = Field(1.0, ge=1.0, le=1.6, description="Punch-in factor, 1.0 = none, 1.15 = typical.")
    note: str = Field("", description="Why this segment is here (for the editor's log).")


class Captions(BaseModel):
    enabled: bool = True
    words_per_screen: int = Field(3, ge=1, le=6)
    font: str = "DejaVu Sans"
    size: int = Field(80, ge=40, le=140, description="Font size at 1080x1920.")
    color: str = "#FFFFFF"
    highlight: str = Field("#FFD400", description="Color of the word being spoken.")
    keywords: list[str] = Field(
        default_factory=list,
        description="Key words to emphasise in captions (matched case-insensitively by word stem).",
    )
    keyword_color: str = Field("#FF4D4D", description="Color of key words when not being spoken.")
    uppercase: bool = True
    y: float = Field(specs.CAPTION_Y, ge=0.3, le=0.78, description="Vertical center, fraction of height.")


class Title(BaseModel):
    """On-screen text (hook headline, label, CTA). Times are on the OUTPUT timeline."""

    text: str
    start: float = 0.0
    end: float = 3.0
    y: float = Field(specs.TITLE_Y, ge=0.14, le=0.78)
    size: int = Field(70, ge=36, le=120)


class MusicSettings(BaseModel):
    enabled: bool = True
    volume_db: float = Field(-20.0, ge=-40, le=0, description="Music gain before ducking.")
    start_offset: float = Field(0.0, ge=0, description="Where to start inside the music file, s.")
    duck: bool = Field(True, description="Lower music automatically while someone speaks.")


class EditPlan(BaseModel):
    segments: list[Segment]
    captions: Captions = Captions()
    titles: list[Title] = []
    music: MusicSettings = MusicSettings()
    word_fixes: dict[str, str] = Field(
        default_factory=dict,
        description="Caption spelling fixes for transcription mistakes: {'wrong': 'right'}.",
    )

    @property
    def duration(self) -> float:
        return sum(s.end - s.start for s in self.segments)


class Project(BaseModel):
    """Everything needed to re-render without the AI: sources + music + plan."""

    sources: list[str]
    music_path: Optional[str] = None
    language: Optional[str] = None
    plan: EditPlan

    def save(self, path: str | Path) -> None:
        Path(path).write_text(self.model_dump_json(indent=2), encoding="utf-8")

    @classmethod
    def load(cls, path: str | Path) -> "Project":
        return cls.model_validate(json.loads(Path(path).read_text(encoding="utf-8")))


def validate(plan: EditPlan, infos: list[MediaInfo]) -> tuple[list[str], list[str]]:
    """Return (errors, warnings). Errors block rendering."""
    errors, warnings = [], []
    if not plan.segments:
        errors.append("Plan has no segments.")
    for i, s in enumerate(plan.segments):
        if not 0 <= s.source < len(infos):
            errors.append(f"segment {i}: source {s.source} does not exist (have {len(infos)}).")
            continue
        dur = infos[s.source].duration
        if s.start < 0 or s.end > dur + 0.05:
            errors.append(f"segment {i}: {s.start}-{s.end}s is outside source length {dur}s.")
        if s.end - s.start < 0.2:
            errors.append(f"segment {i}: too short ({s.end - s.start:.2f}s, min 0.2s).")
        if s.end - s.start > 6 and s.zoom == 1.0:
            warnings.append(f"segment {i}: {s.end - s.start:.1f}s static shot; consider a cut or punch-in.")

    total = plan.duration
    if total < specs.MIN_DURATION:
        errors.append(f"Total duration {total:.1f}s is below {specs.MIN_DURATION}s.")
    if total > specs.MAX_DURATION:
        errors.append(f"Total duration {total:.1f}s exceeds {specs.MAX_DURATION}s.")
    elif total > specs.RECOMMENDED_MAX:
        warnings.append(f"Total duration {total:.1f}s; reels over {specs.RECOMMENDED_MAX:.0f}s lose retention.")

    for t in plan.titles:
        if t.end <= t.start:
            errors.append(f"title '{t.text[:30]}': end must be after start.")
        if t.start >= total:
            warnings.append(f"title '{t.text[:30]}' starts after the video ends.")
    if plan.captions.enabled and abs(plan.captions.y - specs.CAPTION_Y) > 0.15:
        warnings.append("captions far from the recommended safe position (y≈0.63).")
    return errors, warnings
