"""Word-level speech transcription with faster-whisper (runs locally, CPU is fine)."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path


@dataclass
class Word:
    start: float
    end: float
    text: str


def _load_audio(path: str | Path, sr: int = 16000):
    """Decode to 16 kHz mono float32 with ffmpeg (avoids PyAV version breakage)."""
    import subprocess

    import numpy as np

    proc = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", str(sr),
         "-f", "s16le", "-"],
        capture_output=True, check=True,
    )
    return np.frombuffer(proc.stdout, np.int16).astype(np.float32) / 32768.0


def transcribe(path: str | Path, model_size: str = "small", language: str | None = None,
               cache_dir: str | Path | None = None) -> list[Word]:
    """Return words with timestamps. Results are cached next to the work dir."""
    cache = None
    if cache_dir:
        cache = Path(cache_dir) / f"{Path(path).stem}.{model_size}.words.json"
        if cache.exists():
            return [Word(**w) for w in json.loads(cache.read_text())]

    from faster_whisper import WhisperModel  # heavy import, keep lazy

    model = WhisperModel(model_size, device="auto", compute_type="int8")
    segments, _ = model.transcribe(
        _load_audio(path), language=language, word_timestamps=True, vad_filter=True,
    )
    words = [
        Word(round(w.start, 3), round(w.end, 3), w.word.strip())
        for seg in segments for w in (seg.words or []) if w.word.strip()
    ]
    if cache:
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps([asdict(w) for w in words], ensure_ascii=False))
    return words


def phrases(words: list[Word], max_gap: float = 0.6, max_words: int = 14) -> list[dict]:
    """Group words into readable phrases with timestamps, for the agent's overview."""
    out, cur = [], []
    for w in words:
        if cur and (w.start - cur[-1].end > max_gap or len(cur) >= max_words
                    or cur[-1].text.endswith((".", "!", "?", "…"))):
            out.append(cur)
            cur = []
        cur.append(w)
    if cur:
        out.append(cur)
    return [
        {"start": p[0].start, "end": p[-1].end, "text": " ".join(w.text for w in p)}
        for p in out
    ]
