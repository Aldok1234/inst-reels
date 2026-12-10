# reels-agent — AI-монтажёр Instagram Reels

Claude планирует монтаж (хук, нарезка, кадрирование 9:16, субтитры, заголовки),
ffmpeg рендерит. Видео остаётся на вашем компьютере: в API уходят только текст
транскрипта и маленькие превью-кадры.

```bash
pip install -e .          # нужен ffmpeg в PATH
ant auth login            # или export ANTHROPIC_API_KEY=...
reels-agent edit raw.mp4 --language ru --brief "3 ошибки в монтаже, CTA: сохрани" -o reel.mp4
reels-agent edit raw.mp4 --no-ai -o reel.mp4         # без ИИ: вырезать паузы + субтитры
reels-agent render reel.project.json -o reel_v2.mp4  # перерендер после ручных правок
```

База знаний о Reels: [docs/REELS_GUIDE.md](docs/REELS_GUIDE.md). Тесты: `pytest`.
