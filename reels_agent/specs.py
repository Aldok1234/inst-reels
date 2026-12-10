"""Instagram Reels output specs and editing defaults (see docs/REELS_GUIDE.md)."""

WIDTH = 1080
HEIGHT = 1920
FPS = 30

DRAFT_WIDTH = 540
DRAFT_HEIGHT = 960

# Safe zones as fractions of frame height/width covered by Instagram UI.
SAFE_TOP = 0.14
SAFE_BOTTOM = 0.22
SAFE_RIGHT = 0.12

# Default vertical positions (fraction of height, measured from top) for text.
CAPTION_Y = 0.63
TITLE_Y = 0.22

TARGET_LUFS = -14.0
TRUE_PEAK = -1.5

MIN_DURATION = 3.0
MAX_DURATION = 180.0
RECOMMENDED_MAX = 60.0

AUDIO_FADE = 0.015  # seconds of fade at every cut, prevents clicks

FINAL_VIDEO_ARGS = [
    "-c:v", "libx264", "-preset", "medium", "-crf", "18",
    "-maxrate", "12M", "-bufsize", "24M",
    "-profile:v", "high", "-pix_fmt", "yuv420p", "-r", str(FPS),
]
DRAFT_VIDEO_ARGS = [
    "-c:v", "libx264", "-preset", "veryfast", "-crf", "28",
    "-pix_fmt", "yuv420p", "-r", str(FPS),
]
AUDIO_ARGS = ["-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2"]
