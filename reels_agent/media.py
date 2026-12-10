"""Media analysis with ffprobe/ffmpeg: metadata, silences, scene changes, frames."""

from __future__ import annotations

import json
import re
import subprocess
from dataclasses import asdict, dataclass, field
from pathlib import Path


class FFmpegError(RuntimeError):
    pass


def run(cmd: list[str]) -> subprocess.CompletedProcess:
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        tail = "\n".join(proc.stderr.strip().splitlines()[-15:])
        raise FFmpegError(f"{cmd[0]} failed ({proc.returncode}):\n{tail}")
    return proc


@dataclass
class MediaInfo:
    path: str
    duration: float
    width: int
    height: int
    fps: float
    rotation: int
    has_audio: bool
    silences: list[tuple[float, float]] = field(default_factory=list)
    scenes: list[float] = field(default_factory=list)

    @property
    def display_size(self) -> tuple[int, int]:
        """Width/height as the viewer sees them (phone videos carry a rotation tag)."""
        if self.rotation in (90, 270, -90):
            return self.height, self.width
        return self.width, self.height

    def to_dict(self) -> dict:
        d = asdict(self)
        d["display_size"] = list(self.display_size)
        return d


def probe(path: str | Path) -> MediaInfo:
    proc = run([
        "ffprobe", "-v", "error", "-print_format", "json",
        "-show_format", "-show_streams", str(path),
    ])
    data = json.loads(proc.stdout)
    video = next((s for s in data["streams"] if s["codec_type"] == "video"), None)
    if video is None:
        raise FFmpegError(f"{path}: no video stream")
    has_audio = any(s["codec_type"] == "audio" for s in data["streams"])

    num, _, den = video.get("avg_frame_rate", "30/1").partition("/")
    fps = float(num) / float(den or 1) if float(den or 1) else 30.0

    rotation = 0
    for sd in video.get("side_data_list", []) or []:
        if "rotation" in sd:
            rotation = int(sd["rotation"]) % 360
    if "rotate" in video.get("tags", {}):
        rotation = int(video["tags"]["rotate"]) % 360

    duration = float(data["format"].get("duration") or video.get("duration") or 0)
    return MediaInfo(
        path=str(path), duration=round(duration, 3),
        width=int(video["width"]), height=int(video["height"]),
        fps=round(fps, 3), rotation=rotation, has_audio=has_audio,
    )


_SIL_START = re.compile(r"silence_start: (-?[\d.]+)")
_SIL_END = re.compile(r"silence_end: ([\d.]+)")


def detect_silences(path: str | Path, noise_db: float = -35.0,
                    min_len: float = 0.35) -> list[tuple[float, float]]:
    proc = subprocess.run(
        ["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-vn",
         "-af", f"silencedetect=noise={noise_db}dB:d={min_len}", "-f", "null", "-"],
        capture_output=True, text=True,
    )
    silences, start = [], None
    for line in proc.stderr.splitlines():
        if (m := _SIL_START.search(line)):
            start = max(0.0, float(m.group(1)))
        elif (m := _SIL_END.search(line)) and start is not None:
            silences.append((round(start, 3), round(float(m.group(1)), 3)))
            start = None
    return silences


_PTS = re.compile(r"pts_time:([\d.]+)")


def detect_scenes(path: str | Path, threshold: float = 0.3) -> list[float]:
    proc = subprocess.run(
        ["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-an",
         "-vf", f"select='gt(scene,{threshold})',showinfo", "-f", "null", "-"],
        capture_output=True, text=True,
    )
    return [round(float(m.group(1)), 3) for m in _PTS.finditer(proc.stderr)]


def analyze(path: str | Path) -> MediaInfo:
    info = probe(path)
    if info.has_audio:
        info.silences = detect_silences(path)
    info.scenes = detect_scenes(path)
    return info


def extract_frame(path: str | Path, t: float, out: str | Path, width: int = 480) -> Path:
    out = Path(out)
    run([
        "ffmpeg", "-y", "-v", "error", "-ss", f"{max(0.0, t):.3f}", "-i", str(path),
        "-frames:v", "1", "-vf", f"scale={width}:-2", "-q:v", "4", str(out),
    ])
    return out
