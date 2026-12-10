"""Command line: reels-agent edit | render | analyze."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import heuristic
from .edl import Project
from .media import MediaInfo, analyze
from .render import render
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
        from .agent import EditingAgent
        brief = args.brief or ""
        if args.title:
            brief += f"\nUse this hook headline: {args.title}"
        summary = EditingAgent(ws, out, brief, max_duration=args.max_duration).run()
        print("\n" + summary)
    print(f"\nГотово: {out}\nПроект (для правок и перерендера): {out.with_suffix('.project.json')}")
    return 0


def cmd_render(args) -> int:
    project = Project.load(args.project)
    words_file = Path(args.project).with_suffix(".words.json")
    words: dict[int, list[Word]] = {}
    if words_file.exists():
        words = {int(k): [Word(**w) for w in v]
                 for k, v in json.loads(words_file.read_text(encoding="utf-8")).items()}
    infos: list[MediaInfo] = [analyze(s) for s in project.sources]
    out = render(project, infos, words, args.output, Path(args.work_dir), draft=args.draft)
    print(f"Готово: {out}")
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
        sp.add_argument("--language", help="язык речи для Whisper, например ru")
        sp.add_argument("--whisper-model", default="small", help="tiny/base/small/medium/large-v3")
        sp.add_argument("--no-captions", action="store_true", help="без субтитров и транскрипции")

    e = sub.add_parser("edit", help="смонтировать рилс")
    common(e)
    e.add_argument("-o", "--output", default="reel.mp4")
    e.add_argument("--brief", help="задание монтажёру: о чём ролик, стиль, CTA")
    e.add_argument("--title", help="текст хука на первые секунды")
    e.add_argument("--max-duration", type=float, default=60.0)
    e.add_argument("--no-ai", action="store_true", help="без Claude: только вырезать паузы + субтитры")
    e.set_defaults(func=cmd_edit)

    r = sub.add_parser("render", help="перерендерить сохранённый проект")
    r.add_argument("project")
    r.add_argument("-o", "--output", default="reel.mp4")
    r.add_argument("--work-dir", default=".reels_work")
    r.add_argument("--draft", action="store_true", help="быстрый превью 540x960")
    r.set_defaults(func=cmd_render)

    a = sub.add_parser("analyze", help="показать анализ исходников (JSON)")
    common(a)
    a.set_defaults(func=cmd_analyze)

    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
