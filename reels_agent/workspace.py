"""Workspace: analysed sources, transcripts and render helpers shared by the CLI and the agent."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from . import media, specs
from .edl import EditPlan, Project, validate
from .render import render
from .transcribe import Word, phrases, transcribe


@dataclass
class Workspace:
    sources: list[str]
    work_dir: Path
    music_path: str | None = None
    language: str | None = None
    whisper_model: str = "medium"
    transcribe_speech: bool = True
    log: Callable[[str], None] = print
    infos: list[media.MediaInfo] = field(default_factory=list)
    words: dict[int, list[Word]] = field(default_factory=dict)

    def analyze(self) -> None:
        self.work_dir.mkdir(parents=True, exist_ok=True)
        for i, src in enumerate(self.sources):
            self.log(f"[analyze] {src}")
            info = media.analyze(src)
            self.infos.append(info)
            if self.transcribe_speech and info.has_audio:
                self.log(f"[transcribe] {src} (whisper {self.whisper_model})")
                try:
                    self.words[i] = transcribe(src, self.whisper_model, self.language,
                                               cache_dir=self.work_dir / "transcripts")
                except Exception as e:  # model download / decode problems
                    self.log(f"[warn] transcription failed, continuing without captions: {e}")
                    self.words[i] = []
            else:
                self.words[i] = []

    def overview(self) -> dict:
        out = {"sources": [], "output_spec": {
            "size": f"{specs.WIDTH}x{specs.HEIGHT}", "fps": specs.FPS,
            "recommended_max_duration_s": specs.RECOMMENDED_MAX,
            "hard_max_duration_s": specs.MAX_DURATION,
            "music_available": bool(self.music_path),
        }}
        for i, info in enumerate(self.infos):
            out["sources"].append({
                "index": i,
                "file": Path(info.path).name,
                "duration_s": info.duration,
                "display_size": list(info.display_size),
                "fps": info.fps,
                "has_audio": info.has_audio,
                "silences_s": info.silences,
                "scene_changes_s": info.scenes,
                "transcript": phrases(self.words.get(i, [])),
            })
        return out

    def project(self, plan: EditPlan) -> Project:
        return Project(sources=[str(Path(s).resolve()) for s in self.sources],
                       music_path=str(Path(self.music_path).resolve()) if self.music_path else None,
                       language=self.language, plan=plan)

    def check(self, plan: EditPlan) -> tuple[list[str], list[str]]:
        return validate(plan, self.infos)

    def render(self, plan: EditPlan, output: str | Path, draft: bool = False) -> Path:
        return render(self.project(plan), self.infos, self.words, output, self.work_dir, draft=draft)

    def save_project(self, plan: EditPlan, path: str | Path) -> Path:
        self.project(plan).save(path)
        # transcripts are needed to re-render captions without re-running whisper
        (Path(path).with_suffix(".words.json")).write_text(json.dumps(
            {str(k): [w.__dict__ for w in v] for k, v in self.words.items()},
            ensure_ascii=False), encoding="utf-8")
        return Path(path)
