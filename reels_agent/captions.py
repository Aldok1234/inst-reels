"""Build an ASS subtitle file: word-by-word highlighted captions + title overlays."""

from __future__ import annotations

from pathlib import Path

from . import specs
from .edl import EditPlan
from .transcribe import Word


def _ass_color(hex_rgb: str) -> str:
    h = hex_rgb.lstrip("#")
    r, g, b = h[0:2], h[2:4], h[4:6]
    return f"&H00{b}{g}{r}".upper()


def _ts(t: float) -> str:
    t = max(0.0, t)
    cs = int(round(t * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("{", "(").replace("}", ")").replace("\n", "\\N")


def map_words(plan: EditPlan, words_by_source: dict[int, list[Word]]) -> list[list[Word]]:
    """Map source-time words onto the output timeline. Returns one list per segment."""
    out, offset = [], 0.0
    for seg in plan.segments:
        mapped = []
        for w in words_by_source.get(seg.source, []):
            mid = (w.start + w.end) / 2
            if seg.start <= mid <= seg.end:
                text = w.text
                for wrong, right in plan.word_fixes.items():
                    text = text.replace(wrong, right)
                mapped.append(Word(
                    offset + max(w.start, seg.start) - seg.start,
                    offset + min(w.end, seg.end) - seg.start,
                    text,
                ))
        out.append(mapped)
        offset += seg.end - seg.start
    return out


def _chunks(words: list[Word], n: int) -> list[list[Word]]:
    chunks, cur = [], []
    for w in words:
        if cur and (len(cur) >= n or w.start - cur[-1].end > 0.5):
            chunks.append(cur)
            cur = []
        cur.append(w)
        if w.text.endswith((".", "!", "?", "…")):
            chunks.append(cur)
            cur = []
    if cur:
        chunks.append(cur)
    return chunks


def _norm(text: str) -> str:
    return "".join(ch for ch in text.lower() if ch.isalnum())


def is_keyword(text: str, keywords: list[str]) -> bool:
    """Match by prefix so Russian word forms count: 'ошибк' matches 'ошибки', 'ошибкой'."""
    w = _norm(text)
    for k in keywords:
        k = _norm(k)
        if k and (w == k or (len(k) >= 4 and w.startswith(k[: max(4, len(k) - 2)]))):
            return True
    return False


def build_ass(plan: EditPlan, words_by_source: dict[int, list[Word]], out: str | Path) -> Path:
    c = plan.captions
    W, H = specs.WIDTH, specs.HEIGHT
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Caption,{c.font},{c.size},{_ass_color(c.color)},&H000000FF,&H00000000,&H64000000,-1,0,0,0,100,100,0,0,1,6,2,5,90,{int(W * specs.SAFE_RIGHT)},0,1
Style: Title,{c.font},70,&H00000000,&H000000FF,&H00FFFFFF,&H00FFFFFF,-1,0,0,0,100,100,0,0,3,18,0,5,90,{int(W * specs.SAFE_RIGHT)},0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = []
    total = plan.duration
    hl = _ass_color(c.highlight)
    base = _ass_color(c.color)
    kw = _ass_color(c.keyword_color)
    cx = int(W * (1 - specs.SAFE_RIGHT) / 2)

    if c.enabled:
        for seg_words in map_words(plan, words_by_source):
            for chunk in _chunks(seg_words, c.words_per_screen):
                texts = [w.text.upper() if c.uppercase else w.text for w in chunk]
                for i, w in enumerate(chunk):
                    start = chunk[0].start if i == 0 else w.start
                    end = chunk[i + 1].start if i + 1 < len(chunk) else max(w.end, w.start + 0.25)
                    parts = []
                    for j, t in enumerate(texts):
                        t = _escape(t)
                        if j == i:
                            parts.append(f"{{\\c{hl}}}{t}{{\\c{base}}}")
                        elif is_keyword(chunk[j].text, c.keywords):
                            parts.append(f"{{\\c{kw}}}{t}{{\\c{base}}}")
                        else:
                            parts.append(t)
                    pop = "\\fscx112\\fscy112\\t(0,90,\\fscx100\\fscy100)" if i == 0 else ""
                    lines.append(
                        f"Dialogue: 0,{_ts(start)},{_ts(min(end, total))},Caption,,0,0,0,,"
                        f"{{\\an5\\pos({cx},{int(H * c.y)}){pop}}}{' '.join(parts)}"
                    )

    for t in plan.titles:
        lines.append(
            f"Dialogue: 1,{_ts(t.start)},{_ts(min(t.end, total))},Title,,0,0,0,,"
            f"{{\\an5\\pos({cx},{int(H * t.y)})\\fs{t.size}\\fad(150,150)}}{_escape(t.text)}"
        )

    out = Path(out)
    out.write_text(header + "\n".join(lines) + "\n", encoding="utf-8")
    return out
