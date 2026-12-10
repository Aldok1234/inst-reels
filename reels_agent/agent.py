"""The editing agent: Claude plans the edit through tools; ffmpeg does the rendering.

The loop runs on the Messages API tool runner. It is hosted locally on purpose:
the footage stays on your machine and only text and small preview frames are
sent to the API.
"""

from __future__ import annotations

import base64
import json
from pathlib import Path

import anthropic
from anthropic import beta_tool

from . import media
from .edl import EditPlan
from .prompts import SYSTEM_PROMPT
from .workspace import Workspace

MODEL = "claude-opus-5-5"


def _image_block(path: Path) -> dict:
    data = base64.standard_b64encode(path.read_bytes()).decode()
    return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": data}}


class EditingAgent:
    def __init__(self, ws: Workspace, output: Path, brief: str, max_duration: float = 60.0,
                 client: anthropic.Anthropic | None = None, max_iterations: int = 40):
        self.ws = ws
        self.output = Path(output)
        self.brief = brief
        self.max_duration = max_duration
        self.client = client or anthropic.Anthropic()
        self.max_iterations = max_iterations
        self.last_plan: EditPlan | None = None
        self.final_path: Path | None = None
        self.previews = 0
        self.frames_dir = ws.work_dir / "frames"
        self.frames_dir.mkdir(parents=True, exist_ok=True)

    # ---- tools ---------------------------------------------------------------

    def _tools(self):
        ws, agent = self.ws, self

        @beta_tool
        def get_overview() -> str:
            """Analysis of every source clip: duration, size, audio, silences, scene
            changes and the timestamped transcript. Call this first."""
            return json.dumps(ws.overview(), ensure_ascii=False)

        @beta_tool
        def view_frames(source: int, times: list[float]):
            """Look at still frames of a source clip, to find faces/subjects for
            cropping and to judge shots.

            Args:
                source: Source clip index.
                times: Up to 8 timestamps in seconds within that clip.
            """
            if not 0 <= source < len(ws.infos):
                return f"Error: no source {source}."
            blocks: list[dict] = []
            for t in times[:8]:
                t = min(max(0.0, t), max(0.0, ws.infos[source].duration - 0.05))
                p = media.extract_frame(ws.sources[source], t,
                                        agent.frames_dir / f"src{source}_{t:.2f}.jpg")
                blocks += [{"type": "text", "text": f"source {source} @ {t:.2f}s"}, _image_block(p)]
            return blocks

        @beta_tool
        def render_preview(plan: EditPlan):
            """Validate the edit plan and render a fast low-res preview. Returns
            errors (fix and retry) or warnings plus frames of the rendered result,
            so you can check framing, captions and titles.

            Args:
                plan: The full edit plan.
            """
            errors, warnings = ws.check(plan)
            if plan.duration > agent.max_duration + 0.5:
                errors.append(f"Duration {plan.duration:.1f}s exceeds the brief's max "
                              f"{agent.max_duration:.0f}s.")
            if errors:
                return "Plan rejected:\n- " + "\n- ".join(errors)
            agent.previews += 1
            out = ws.work_dir / f"preview_{agent.previews}.mp4"
            try:
                ws.render(plan, out, draft=True)
            except media.FFmpegError as e:
                return f"Render failed: {e}"
            agent.last_plan = plan
            dur = plan.duration
            blocks: list[dict] = [{"type": "text", "text": (
                f"Preview rendered: {out.name}, {dur:.1f}s, {len(plan.segments)} segments.\n"
                + ("Warnings:\n- " + "\n- ".join(warnings) if warnings else "No warnings.")
            )}]
            for frac in (0.04, 0.3, 0.55, 0.8):
                t = dur * frac
                p = media.extract_frame(out, t, agent.frames_dir / f"preview{agent.previews}_{t:.2f}.jpg",
                                        width=360)
                blocks += [{"type": "text", "text": f"output @ {t:.1f}s"}, _image_block(p)]
            return blocks

        @beta_tool
        def render_final() -> str:
            """Render the last successfully previewed plan at full quality
            (1080x1920) and save the project file. Call once you are satisfied."""
            if agent.last_plan is None:
                return "Error: render a preview first."
            try:
                agent._finalize(agent.last_plan)
            except media.FFmpegError as e:
                return f"Render failed: {e}"
            return f"Final video saved to {agent.final_path}."

        return [get_overview, view_frames, render_preview, render_final]

    # ---- run -------------------------------------------------------------------

    def _finalize(self, plan: EditPlan) -> None:
        self.ws.log(f"[render] final -> {self.output}")
        self.ws.render(plan, self.output, draft=False)
        self.ws.save_project(plan, self.output.with_suffix(".project.json"))
        self.final_path = self.output

    def run(self) -> str:
        user = (
            f"Brief from the user:\n{self.brief or '(no brief: make the best Reel from this footage)'}\n\n"
            f"Max duration: {self.max_duration:.0f} s. "
            f"Background music file provided: {'yes' if self.ws.music_path else 'no'}."
        )
        runner = self.client.beta.messages.tool_runner(
            model=MODEL,
            max_tokens=16000,
            system=SYSTEM_PROMPT,
            thinking={"type": "adaptive"},
            output_config={"effort": "high"},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            tools=self._tools(),
            messages=[{"role": "user", "content": user}],
            max_iterations=self.max_iterations,
        )
        final_text = ""
        last = None
        for message in runner:
            last = message
            for block in message.content:
                if block.type == "text" and block.text.strip():
                    self.ws.log(f"[agent] {block.text.strip()}")
                    final_text = block.text.strip()
                elif block.type == "tool_use":
                    self.ws.log(f"[tool] {block.name}")

        if last is not None and last.stop_reason == "refusal":
            raise RuntimeError("The model declined this request.")
        if self.final_path is None and self.last_plan is not None:
            self.ws.log("[agent] no final render requested; rendering the last preview plan.")
            self._finalize(self.last_plan)
        if self.final_path is None:
            raise RuntimeError("The agent finished without producing a valid plan.")
        return final_text
