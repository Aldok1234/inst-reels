"""End-to-end tests on synthetic footage generated with ffmpeg (no network needed)."""

import subprocess
from pathlib import Path

import pytest

from reels_agent import heuristic
from reels_agent.captions import build_ass, map_words
from reels_agent.edl import EditPlan, Segment, Title
from reels_agent.media import probe
from reels_agent.render import measure_lufs
from reels_agent.transcribe import Word
from reels_agent.workspace import Workspace


def _ff(*args):
    subprocess.run(["ffmpeg", "-y", "-v", "error", *args], check=True)


@pytest.fixture(scope="session")
def footage(tmp_path_factory) -> Path:
    """10 s, 1280x720, tone bursts separated by silences: 0-2 tone, 2-3.5 silence, ..."""
    d = tmp_path_factory.mktemp("src")
    expr = "if(lt(mod(t,3.5),2),0.4*sin(2*PI*330*t),0)"
    out = d / "talk.mp4"
    _ff("-f", "lavfi", "-i", "testsrc2=s=1280x720:r=30:d=10",
        "-f", "lavfi", "-i", f"aevalsrc='{expr}':s=48000:d=10",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(out))
    return out


@pytest.fixture
def ws(footage, tmp_path) -> Workspace:
    w = Workspace(sources=[str(footage)], work_dir=tmp_path / "work",
                  transcribe_speech=False, log=lambda *_: None)
    w.analyze()
    w.words[0] = [Word(0.1, 0.5, "Три"), Word(0.6, 1.0, "ошибки"), Word(1.1, 1.8, "монтажа."),
                  Word(3.6, 4.2, "Первая"), Word(4.3, 5.0, "ошибка")]
    return w


def test_analysis_finds_silences(ws):
    info = ws.infos[0]
    assert info.display_size == (1280, 720)
    assert len(info.silences) >= 2
    s, e = info.silences[0]
    assert 1.9 < s < 2.2 and 3.3 < e < 3.6


def test_heuristic_removes_silence(ws):
    plan = heuristic.plan(ws.infos, hook_title="Хук")
    assert 5.0 < plan.duration < 8.0
    assert len(plan.segments) == 3
    assert plan.segments[1].zoom > 1.0
    assert ws.check(plan)[0] == []


def test_validation_rejects_bad_plan(ws):
    plan = EditPlan(segments=[Segment(source=0, start=5, end=50), Segment(source=3, start=0, end=1)])
    errors, _ = ws.check(plan)
    assert any("outside source" in e for e in errors)
    assert any("does not exist" in e for e in errors)


def test_words_map_to_output_timeline(ws):
    plan = EditPlan(segments=[Segment(source=0, start=3.5, end=5.5), Segment(source=0, start=0, end=2)])
    seg_words = map_words(plan, ws.words)
    assert [w.text for w in seg_words[0]] == ["Первая", "ошибка"]
    assert seg_words[0][0].start == pytest.approx(0.1)
    assert seg_words[1][0].start == pytest.approx(2.1)  # offset by first segment length


def test_ass_has_highlight_and_title(ws, tmp_path):
    plan = EditPlan(segments=[Segment(source=0, start=0, end=2)],
                    titles=[Title(text="3 ошибки", end=1.5)], word_fixes={"ошибки": "ОШИБКИ"})
    text = build_ass(plan, ws.words, tmp_path / "c.ass").read_text(encoding="utf-8")
    assert "PlayResY: 1920" in text
    assert "\\c&H0000D4FF&" in text or "&H0000D4FF" in text
    assert "3 ошибки" in text and "ОШИБКИ" in text


@pytest.mark.parametrize("framing", ["crop", "blur"])
def test_final_render_meets_spec(ws, tmp_path, framing):
    plan = EditPlan(segments=[
        Segment(source=0, start=3.5, end=5.5, framing=framing, zoom=1.15, focus_x=0.3),
        Segment(source=0, start=0, end=2, framing=framing),
    ], titles=[Title(text="Хук", end=1.5)])
    out = ws.render(plan, tmp_path / "reel.mp4")
    info = probe(out)
    assert (info.width, info.height) == (1080, 1920)
    assert info.fps == pytest.approx(30, abs=0.01)
    assert info.duration == pytest.approx(4.0, abs=0.1)
    assert measure_lufs(out) == pytest.approx(-14, abs=1.0)


def test_draft_render_with_music(ws, tmp_path):
    music = tmp_path / "m.wav"
    _ff("-f", "lavfi", "-i", "sine=f=110:d=3", str(music))
    ws.music_path = str(music)  # shorter than the video: must loop
    plan = heuristic.plan(ws.infos)
    out = ws.render(plan, tmp_path / "draft.mp4", draft=True)
    info = probe(out)
    assert (info.width, info.height) == (540, 960)
    assert info.duration == pytest.approx(plan.duration, abs=0.15)


def test_agent_tools_drive_the_render(ws, tmp_path):
    """Call the agent's tools the way the tool runner would, without the API."""
    from reels_agent.agent import EditingAgent

    agent = EditingAgent(ws, tmp_path / "final.mp4", "brief", client=object())
    tools = {t.name: t for t in agent._tools()}
    assert "sources" in tools["get_overview"].call({})

    frames = tools["view_frames"].call({"source": 0, "times": [1.0, 99]})
    assert sum(b["type"] == "image" for b in frames) == 2

    bad = tools["render_preview"].call({"plan": {"segments": [{"source": 0, "start": 0, "end": 0.1}]}})
    assert "rejected" in bad

    assert "preview first" in tools["render_final"].call({})
    plan = {"segments": [{"source": 0, "start": 3.5, "end": 5.5, "zoom": 1.2},
                         {"source": 0, "start": 0, "end": 2}],
            "titles": [{"text": "Хук", "end": 1.5}]}
    preview = tools["render_preview"].call({"plan": plan})
    assert sum(b["type"] == "image" for b in preview) == 4
    assert "final.mp4" in tools["render_final"].call({})
    assert (tmp_path / "final.project.json").exists()


def test_keyword_matching_handles_russian_forms():
    from reels_agent.captions import is_keyword
    assert is_keyword("ОШИБКИ,", ["ошибка"])
    assert is_keyword("ошибкой", ["ошибка"])
    assert not is_keyword("в", ["ошибка"])
    assert not is_keyword("деньги", ["ошибка"])
