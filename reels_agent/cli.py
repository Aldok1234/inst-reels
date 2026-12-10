"""Command line: reels-agent prepare | render | sheet | edit | analyze."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

from . import heuristic
from .edl import Project
from .media import MediaInfo, probe, run
from .render import measure_lufs, render
from .transcribe import Word
from .workspace import Workspace


def _ws(args) -> Workspace:
    ws = Workspace(
        sources=args.inputs, work_dir=Path(args.work_dir), music_path=args.music,
        language=args.language, whisper_model=args.whisper_model,
        transcribe_speech=not args.no_captions,
    )
    ws.analyze()
    return ws


def cmd_prepare(args) -> int:
    """Analyse + transcribe, write overview.json, words and a starter project.json."""
    ws = _ws(args)
    work = Path(args.work_dir)
    overview = ws.overview()
    for i, src in enumerate(overview["sources"]):
        src["words"] = [asdict(w) for w in ws.words.get(i, [])]
    (work / "overview.json").write_text(json.dumps(overview, ensure_ascii=False, indent=1),
                                        encoding="utf-8")
    plan = heuristic.plan(ws.infos, max_duration=args.max_duration)
    if args.no_captions:
        plan.captions.enabled = False
    ws.save_project(plan, work / "project.json")
    for i, src in enumerate(overview["sources"]):
        print(f"[{i}] {src['file']}: {src['duration_s']}s {src['display_size']} "
              f"audio={src['has_audio']} words={len(src['words'])}")
        for p in src["transcript"]:
            print(f"    {p['start']:7.2f}-{p['end']:7.2f}  {p['text']}")
    print(f"\noverview: {work / 'overview.json'}\nstarter plan: {work / 'project.json'} "
          f"({plan.duration:.1f}s, silence removed)")
    return 0


def _load_words(project_path: Path) -> dict[int, list[Word]]:
    f = project_path.with_suffix(".words.json")
    if not f.exists():
        return {}
    return {int(k): [Word(**w) for w in v] for k, v in json.loads(f.read_text(encoding="utf-8")).items()}


def cmd_render(args) -> int:
    project = Project.load(args.project)
    words = _load_words(Path(args.project))
    infos: list[MediaInfo] = [probe(s) for s in project.sources]
    from .edl import validate
    errors, warnings = validate(project.plan, infos)
    for w in warnings:
        print(f"[warn] {w}")
    if errors:
        print("\n".join(f"[error] {e}" for e in errors), file=sys.stderr)
        return 1
    out = render(project, infos, words, args.output, Path(args.work_dir), draft=args.draft)
    info = probe(out)
    lufs = "" if args.draft else f", {measure_lufs(out):.1f} LUFS"
    print(f"Готово: {out} ({info.width}x{info.height}, {info.duration:.1f}s{lufs})")
    return 0


def cmd_sheet(args) -> int:
    """Contact sheet of frames at evenly spaced (or given) times, for a quick visual check."""
    info = probe(args.video)
    n = args.count
    times = args.times or [info.duration * (k + 0.5) / n for k in range(n)]
    out = Path(args.output or Path(args.video).with_suffix(".sheet.jpg"))
    fps = info.fps or 30
    sel = "+".join(f"eq(n\\,{int(t * fps)})" for t in times)
    cols = min(len(times), 6)
    rows = (len(times) + cols - 1) // cols
    run(["ffmpeg", "-y", "-v", "error", "-i", args.video,
         "-vf", f"select='{sel}',scale={args.width}:-2,tile={cols}x{rows}",
         "-frames:v", "1", "-fps_mode", "vfr", str(out)])
    print(f"{out}  (t = {', '.join(f'{t:.1f}' for t in times)})")
    return 0


def cmd_edit(args) -> int:
    ws = _ws(args)
    out = Path(args.output)
    if args.no_ai:
        plan = heuristic.plan(ws.infos, max_duration=args.max_duration, hook_title=args.title)
        if args.no_captions:
            plan.captions.enabled = False
        errors, warnings = ws.check(plan)
        for w in warnings:
            print(f"[warn] {w}")
        if errors:
            print("\n".join(f"[error] {e}" for e in errors), file=sys.stderr)
            return 1
        print(f"[render] {out} ({plan.duration:.1f}s, {len(plan.segments)} segments)")
        ws.render(plan, out)
        ws.save_project(plan, out.with_suffix(".project.json"))
    else:
        from .agent import EditingAgent  # standalone mode via the Claude API
        brief = args.brief or ""
        if args.title:
            brief += f"\nUse this hook headline: {args.title}"
        summary = EditingAgent(ws, out, brief, max_duration=args.max_duration).run()
        print("\n" + summary)
    print(f"\nГотово: {out}\nПроект: {out.with_suffix('.project.json')}")
    return 0


def cmd_analyze(args) -> int:
    ws = _ws(args)
    print(json.dumps(ws.overview(), ensure_ascii=False, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="reels-agent", description="AI-монтажёр Instagram Reels")
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp):
        sp.add_argument("inputs", nargs="+", help="исходные видео")
        sp.add_argument("--work-dir", default=".reels_work")
        sp.add_argument("--music", help="фоновая музыка (mp3/wav)")
        sp.add_argument("--language", default="ru", help="язык речи для Whisper")
        sp.add_argument("--whisper-model", default="medium", help="tiny/base/small/medium/large-v3")
        sp.add_argument("--no-captions", action="store_true", help="без субтитров и транскрипции")
        sp.add_argument("--max-duration", type=float, default=90.0)

    pr = sub.add_parser("prepare", help="анализ + транскрипт + стартовый план (для Claude Code)")
    common(pr)
    pr.set_defaults(func=cmd_prepare)

    r = sub.add_parser("render", help="отрендерить project.json")
    r.add_argument("project")
    r.add_argument("-o", "--output", default="reel.mp4")
    r.add_argument("--work-dir", default=".reels_work")
    r.add_argument("--draft", action="store_true", help="быстрый превью 540x960")
    r.set_defaults(func=cmd_render)

    s = sub.add_parser("sheet", help="лист кадров из видео для проверки")
    s.add_argument("video")
    s.add_argument("-o", "--output")
    s.add_argument("--count", type=int, default=6)
    s.add_argument("--times", type=float, nargs="*")
    s.add_argument("--width", type=int, default=270)
    s.set_defaults(func=cmd_sheet)

    e = sub.add_parser("edit", help="смонтировать целиком (API-режим или --no-ai)")
    common(e)
    e.add_argument("-o", "--output", default="reel.mp4")
    e.add_argument("--brief", help="задание монтажёру")
    e.add_argument("--title", help="текст хука на первые секунды")
    e.add_argument("--no-ai", action="store_true", help="без ИИ: вырезать паузы + субтитры")
    e.set_defaults(func=cmd_edit)

    a = sub.add_parser("analyze", help="показать анализ исходников (JSON)")
    common(a)
    a.set_defaults(func=cmd_analyze)

    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
