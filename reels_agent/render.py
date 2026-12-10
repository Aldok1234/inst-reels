"""Deterministic ffmpeg renderer: EditPlan -> 9:16 MP4 ready for Instagram Reels."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

from . import specs
from .captions import build_ass
from .edl import Project, Segment
from .media import MediaInfo, run
from .transcribe import Word


def _even(x: float) -> int:
    return max(2, int(round(x / 2)) * 2)


def _video_chain(seg: Segment, W: int, H: int) -> str:
    fx, fy, z = seg.focus_x, seg.focus_y, seg.zoom
    if seg.framing == "crop":
        sw, sh = _even(W * z), _even(H * z)
        return (
            f"scale={sw}:{sh}:force_original_aspect_ratio=increase,"
            f"crop={W}:{H}:(iw-{W})*{fx:.4f}:(ih-{H})*{fy:.4f}"
        )
    # blur: whole frame on top of a blurred, zoomed copy of itself
    chain = (
        f"split=2[bg][fg];"
        f"[bg]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
        f"boxblur=luma_radius=min(h\\,w)/20:luma_power=2,eq=brightness=-0.08[bgb];"
        f"[fg]scale={W}:{H}:force_original_aspect_ratio=decrease[fgs];"
        f"[bgb][fgs]overlay=(W-w)/2:(H-h)/2"
    )
    if z > 1.0:
        cw, ch = _even(W / z), _even(H / z)
        chain += f",crop={cw}:{ch}:({W}-{cw})*{fx:.4f}:({H}-{ch})*{fy:.4f},scale={W}:{H}"
    return chain


def _filter_path(p: Path) -> str:
    """Escape a path for use inside an ffmpeg filter argument."""
    s = str(p.resolve())
    return s.replace("\\", "/").replace(":", "\\:").replace("'", "\\'")


def render(project: Project, infos: list[MediaInfo], words_by_source: dict[int, list[Word]],
           output: str | Path, work_dir: str | Path, draft: bool = False) -> Path:
    plan = project.plan
    W, H = (specs.DRAFT_WIDTH, specs.DRAFT_HEIGHT) if draft else (specs.WIDTH, specs.HEIGHT)
    work_dir = Path(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)

    inputs: list[str] = []
    for src in project.sources:
        inputs += ["-i", src]

    total = plan.duration
    parts, concat_in = [], []
    for i, seg in enumerate(plan.segments):
        length = seg.end - seg.start
        parts.append(
            f"[{seg.source}:v]trim=start={seg.start:.3f}:end={seg.end:.3f},setpts=PTS-STARTPTS,"
            f"{_video_chain(seg, W, H)},fps={specs.FPS},setsar=1,format=yuv420p[v{i}]"
        )
        fade = min(specs.AUDIO_FADE, length / 4)
        if infos[seg.source].has_audio:
            parts.append(
                f"[{seg.source}:a]atrim=start={seg.start:.3f}:end={seg.end:.3f},asetpts=PTS-STARTPTS,"
                f"aformat=sample_rates=48000:channel_layouts=stereo,"
                f"afade=t=in:d={fade:.3f},afade=t=out:st={length - fade:.3f}:d={fade:.3f}[a{i}]"
            )
        else:
            parts.append(
                f"anullsrc=r=48000:cl=stereo,atrim=duration={length:.3f},asetpts=PTS-STARTPTS[a{i}]"
            )
        concat_in.append(f"[v{i}][a{i}]")
    parts.append(f"{''.join(concat_in)}concat=n={len(plan.segments)}:v=1:a=1[vc][ac]")

    # Captions and titles
    vlabel = "vc"
    if (plan.captions.enabled and any(words_by_source.values())) or plan.titles:
        ass = build_ass(plan, words_by_source, work_dir / f"{output.stem}.ass")
        parts.append(f"[vc]subtitles=filename='{_filter_path(ass)}'[vs]")
        vlabel = "vs"

    # Music with ducking under the voice, then loudness normalisation
    alabel = "ac"
    use_music = project.music_path and plan.music.enabled
    if use_music:
        m_idx = len(project.sources)
        inputs = inputs + ["-stream_loop", "-1", "-ss", f"{plan.music.start_offset:.3f}",
                           "-i", project.music_path]
        parts.append(
            f"[{m_idx}:a]aformat=sample_rates=48000:channel_layouts=stereo,"
            f"atrim=duration={total:.3f},volume={plan.music.volume_db}dB,"
            f"afade=t=in:d=0.5,afade=t=out:st={max(0.0, total - 1.0):.3f}:d=1[m]"
        )
        if plan.music.duck:
            parts.append("[ac]asplit=2[voice][sc]")
            parts.append("[m][sc]sidechaincompress=threshold=0.02:ratio=8:attack=20:release=350[md]")
            parts.append("[voice][md]amix=inputs=2:duration=first:normalize=0[mix]")
        else:
            parts.append("[ac][m]amix=inputs=2:duration=first:normalize=0[mix]")
        alabel = "mix"
    parts.append(
        f"[{alabel}]loudnorm=I={specs.TARGET_LUFS}:TP={specs.TRUE_PEAK}:LRA=11,"
        f"aresample=48000[aout]"
    )

    cmd = [
        "ffmpeg", "-y", "-v", "error", *inputs,
        "-filter_complex", ";".join(parts),
        "-map", f"[{vlabel}]", "-map", "[aout]",
        *(specs.DRAFT_VIDEO_ARGS if draft else specs.FINAL_VIDEO_ARGS),
        *specs.AUDIO_ARGS,
        "-t", f"{total:.3f}", "-movflags", "+faststart", str(output),
    ]
    (work_dir / f"{output.stem}.ffmpeg.txt").write_text(" ".join(cmd), encoding="utf-8")
    run(cmd)
    if not draft:
        _correct_loudness(output, work_dir)
    return output


_INTEGRATED = re.compile(r"I:\s+(-?[\d.]+) LUFS")


def measure_lufs(path: Path) -> float | None:
    proc = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-vn",
                           "-af", "ebur128", "-f", "null", "-"], capture_output=True, text=True)
    found = _INTEGRATED.findall(proc.stderr)
    return float(found[-1]) if found else None


def _correct_loudness(output: Path, work_dir: Path) -> None:
    """Single-pass loudnorm drifts on short clips; nudge the result onto target."""
    lufs = measure_lufs(output)
    if lufs is None or lufs < -60 or abs(lufs - specs.TARGET_LUFS) < 0.5:
        return
    gain = specs.TARGET_LUFS - lufs
    tmp = work_dir / f"{output.stem}.loud{output.suffix}"
    limit = 10 ** (specs.TRUE_PEAK / 20)
    run(["ffmpeg", "-y", "-v", "error", "-i", str(output), "-c:v", "copy",
         "-af", f"volume={gain:.2f}dB,alimiter=limit={limit:.3f}:level=disabled",
         *specs.AUDIO_ARGS, "-movflags", "+faststart", str(tmp)])
    tmp.replace(output)
