# inst-reels — продюсер, сценарист и монтажёр Instagram Reels

Три агента Claude Code в одном репозитории:

- **Продюсер** (`/producer`) — главный. Учит строить личный бренд по шагам
  (по курсу Калеба Ралстона, [brand/COURSE.md](brand/COURSE.md)), ведёт стратегию
  ([brand/STRATEGY.md](brand/STRATEGY.md)), план недели и аналитику роликов.
  Сценарист и монтажёр работают по его стратегии.
- **Монтажёр** (`/montage`). Пришлите видео в чат, получите готовый рилс:
  вырезаны паузы и оговорки, хук стоит первым, субтитры с подсветкой слов и
  ключевыми словами, заголовок, 1080×1920, −14 LUFS. Правки пишите текстом.
- **Сценарист** (`/script`). Надиктуйте мысли, получите сценарий (3 варианта
  хука, тезисы, концовка). Всё ценное сохраняется в **банк идей**
  ([ideas/BANK.md](ideas/BANK.md)).

Монтажёр находит сценарий к видео в `scripts/` и монтирует по нему.

## Вручную (без Claude)

```bash
pip install -e .   # нужен ffmpeg
python -m reels_agent prepare raw.mp4 --work-dir .reels_work/x   # анализ + стартовый план
python -m reels_agent render .reels_work/x/project.json -o reel.mp4
python -m reels_agent edit raw.mp4 --no-ai -o reel.mp4           # просто вырезать паузы + субтитры
```

Без Claude Code тоже можно: `reels-agent edit raw.mp4 --brief "..."` с API-ключом
(`ant auth login` или `ANTHROPIC_API_KEY`).

База знаний о Reels: [docs/REELS_GUIDE.md](docs/REELS_GUIDE.md). Тесты: `python -m pytest -q`.
