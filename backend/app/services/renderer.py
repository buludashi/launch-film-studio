from __future__ import annotations

import asyncio
import base64
import contextlib
import inspect
import json
import os
import signal
import shutil
import sys
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from playwright.async_api import (
    Browser,
    BrowserContext,
    Error as PlaywrightError,
    async_playwright,
)

from app.core.config import Settings, load_settings


class RenderError(RuntimeError):
    """Raised when the deterministic scene or FFmpeg render fails."""


ProgressCallback = Callable[[float, str], Awaitable[None] | None]


async def _notify(
    callback: ProgressCallback | None,
    fraction: float,
    message: str,
) -> None:
    if callback is None:
        return
    result = callback(fraction, message)
    if inspect.isawaitable(result):
        await result


def _data_uri(path: Path) -> str:
    mime = "image/png" if path.suffix.lower() == ".png" else "image/jpeg"
    payload = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{payload}"


def _build_scene_html(
    plan: dict[str, Any],
    capture: dict[str, Any],
    capture_dir: Path,
) -> str:
    assets: dict[str, str] = {}
    for visual in capture.get("visuals") or []:
        visual_id = str(visual.get("id") or "")
        filename = str(visual.get("file") or "")
        path = capture_dir / filename
        if visual_id and path.exists() and visual_id not in assets:
            assets[visual_id] = _data_uri(path)
    if "hero" not in assets:
        raise RenderError("The hero screenshot is missing from the capture.")

    template_path = (
        Path(__file__).resolve().parents[1] / "templates" / "video.html"
    )
    template = template_path.read_text(encoding="utf-8")
    plan_json = json.dumps(plan, ensure_ascii=False).replace("</", "<\\/")
    assets_json = json.dumps(assets).replace("</", "<\\/")
    return template.replace("__PLAN_JSON__", plan_json).replace(
        "__ASSETS_JSON__", assets_json
    )


def _poster_time(plan: dict[str, Any]) -> float:
    cursor = 0.0
    for scene in plan.get("scenes") or []:
        duration = float(scene.get("duration") or 0)
        if scene.get("kind") == "product":
            return cursor + min(2.45, duration * 0.52)
        cursor += duration
    return min(6.7, float(plan.get("duration") or 24) * 0.28)


RENDER_CHUNK_FRAMES = 120


def _launch_options(settings: Settings) -> dict[str, Any]:
    options: dict[str, Any] = {
        "headless": True,
        "args": [
            "--disable-dev-shm-usage",
            "--disable-gpu",
            "--hide-scrollbars",
            "--no-sandbox",
        ],
    }
    if settings.browser_executable:
        options["executable_path"] = settings.browser_executable
    return options


async def _audit_layout(page: Any) -> None:
    layout_issues = await page.evaluate(
        """
        () => {
          const issues = [];
          document.querySelectorAll('.fit').forEach((node) => {
            const limit = Number(node.dataset.maxHeight || 0);
            if (limit && node.scrollHeight > limit + 2) {
              issues.push(`${node.className}: text exceeds ${limit}px`);
            }
          });
          const critical = '.fit, .browser, .opening-footer, .closing-action';
          let cursor = 0;
          PLAN.scenes.forEach((scene) => {
            window.renderAt(cursor + Number(scene.duration) * 0.58);
            document.querySelectorAll(critical).forEach((node) => {
              const parentScene = node.closest('.scene');
              if (!parentScene || parentScene.style.visibility !== 'visible') return;
              const rect = node.getBoundingClientRect();
              if (
                rect.left < -2 || rect.top < -2 ||
                rect.right > 1922 || rect.bottom > 1082
              ) {
                issues.push(
                  `${node.className}: outside frame ` +
                  `[${Math.round(rect.left)},${Math.round(rect.top)},` +
                  `${Math.round(rect.right)},${Math.round(rect.bottom)}]`
                );
              }
            });
            cursor += Number(scene.duration);
          });
          return issues;
        }
        """
    )
    if layout_issues:
        raise RenderError(
            "The scene layout did not fit safely: "
            + "; ".join(layout_issues[:4])
        )


async def _render_browser_chunk(
    html: str,
    plan: dict[str, Any],
    frames_dir: Path,
    poster_path: Path,
    *,
    fps: int,
    total_frames: int,
    start_frame: int,
    end_frame: int,
    settings: Settings,
    progress: ProgressCallback | None,
    render_poster: bool,
) -> None:
    browser: Browser | None = None
    context: BrowserContext | None = None
    try:
        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(**_launch_options(settings))
            context = await browser.new_context(
                viewport={"width": 1920, "height": 1080},
                device_scale_factor=1,
                color_scheme="light",
                reduced_motion="reduce",
            )
            page = await context.new_page()
            await page.set_content(html, wait_until="load", timeout=45000)
            await page.evaluate(
                "() => document.fonts.ready.then(() => { window.fitAll(); return true; })"
            )
            if start_frame == 0:
                await _audit_layout(page)

            for frame in range(start_frame, end_frame):
                time = frame / fps
                await page.evaluate("(time) => window.renderAt(time)", time)
                await page.screenshot(
                    path=str(frames_dir / f"frame-{frame:05d}.jpg"),
                    type="jpeg",
                    quality=94,
                    animations="disabled",
                    caret="hide",
                )
                if frame % 12 == 0 or frame == total_frames - 1:
                    await _notify(
                        progress,
                        (frame + 1) / total_frames * 0.94,
                        f"Rendering frame {frame + 1} of {total_frames}",
                    )

            if render_poster:
                await page.evaluate(
                    "(time) => window.renderAt(time)",
                    _poster_time(plan),
                )
                await page.screenshot(
                    path=str(poster_path),
                    type="png",
                    animations="disabled",
                    caret="hide",
                )
    except PlaywrightError as exc:
        raise RenderError(f"Browser frame rendering failed: {exc.message}") from exc
    finally:
        if context is not None:
            with contextlib.suppress(PlaywrightError):
                await context.close()
        if browser is not None:
            with contextlib.suppress(PlaywrightError):
                await browser.close()


async def _render_frames(
    html: str,
    plan: dict[str, Any],
    job_dir: Path,
    settings: Settings,
    progress: ProgressCallback | None,
) -> tuple[Path, Path, Path]:
    frames_dir = job_dir / "frames"
    if frames_dir.exists():
        shutil.rmtree(frames_dir)
    frames_dir.mkdir(parents=True, exist_ok=True)

    fps = int(plan.get("fps") or 24)
    duration = float(plan.get("duration") or 24)
    total_frames = round(fps * duration)
    scene_html = job_dir / "scene.html"
    scene_html.write_text(html, encoding="utf-8")
    poster_path = job_dir / "poster.png"

    for start_frame in range(0, total_frames, RENDER_CHUNK_FRAMES):
        end_frame = min(total_frames, start_frame + RENDER_CHUNK_FRAMES)
        await _render_browser_chunk(
            html,
            plan,
            frames_dir,
            poster_path,
            fps=fps,
            total_frames=total_frames,
            start_frame=start_frame,
            end_frame=end_frame,
            settings=settings,
            progress=progress,
            render_poster=end_frame == total_frames,
        )
        # Give the OS a brief moment to reclaim the just-exited browser.
        await asyncio.sleep(0.35)
    return frames_dir, poster_path, scene_html


async def _encode_video(
    frames_dir: Path,
    music_path: Path,
    output_path: Path,
    plan: dict[str, Any],
    settings: Settings,
) -> None:
    fps = int(plan.get("fps") or 24)
    duration = float(plan.get("duration") or 24)
    fade_start = max(0.0, duration - 0.9)
    audio_filter = (
        f"afade=t=in:st=0:d=0.65,"
        f"afade=t=out:st={fade_start:.3f}:d=0.9,"
        "volume=0.84"
    )
    command = [
        settings.ffmpeg_binary,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-filter_threads",
        "1",
        "-framerate",
        str(fps),
        "-start_number",
        "0",
        "-i",
        str(frames_dir / "frame-%05d.jpg"),
        "-stream_loop",
        "-1",
        "-i",
        str(music_path),
        "-t",
        f"{duration:.3f}",
        "-map",
        "0:v:0",
        "-map",
        "1:a:0",
        "-vf",
        "scale=1920:1080:in_range=pc:out_range=tv,format=yuv420p",
        "-pix_fmt",
        "yuv420p",
        "-color_range",
        "tv",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "20",
        "-threads",
        "2",
        "-r",
        str(fps),
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-ar",
        "48000",
        "-ac",
        "2",
        "-af",
        audio_filter,
        "-shortest",
        "-movflags",
        "+faststart",
        str(output_path),
    ]
    process = await asyncio.create_subprocess_exec(
        *command,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    _, stderr = await process.communicate()
    if process.returncode != 0:
        detail = stderr.decode("utf-8", errors="replace")[-1400:]
        detail = detail or "process terminated without stderr"
        raise RenderError(
            f"FFmpeg encoding failed (exit {process.returncode}): {detail}"
        )


async def _run_frame_worker(
    job_dir: Path,
    progress: ProgressCallback | None,
) -> None:
    """Run Chromium in an isolated process group, then reclaim all memory."""
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "app.services.renderer",
        "--frame-worker",
        str(job_dir),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        start_new_session=os.name == "posix",
    )

    async def read_events() -> None:
        assert process.stdout is not None
        while line := await process.stdout.readline():
            try:
                event = json.loads(line.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                continue
            if event.get("type") == "progress":
                await _notify(
                    progress,
                    float(event.get("fraction") or 0),
                    str(event.get("message") or "Rendering frames"),
                )

    async def read_stderr() -> bytes:
        assert process.stderr is not None
        return await process.stderr.read()

    events_task = asyncio.create_task(read_events())
    stderr_task = asyncio.create_task(read_stderr())
    returncode = await process.wait()
    await events_task
    stderr = await stderr_task

    if os.name == "posix":
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(process.pid, signal.SIGKILL)

    if returncode != 0:
        detail = stderr.decode("utf-8", errors="replace")[-1600:]
        detail = detail or "frame worker exited without an error message"
        raise RenderError(f"Browser frame worker failed: {detail}")


async def render_video(
    plan: dict[str, Any],
    capture: dict[str, Any],
    job_dir: Path,
    settings: Settings,
    progress: ProgressCallback | None = None,
) -> dict[str, Path]:
    capture_dir = job_dir / "capture"
    music_path = settings.music_dir / str(plan.get("music") or "")
    if not music_path.exists():
        raise RenderError(f"The selected music track is missing: {music_path.name}")

    frames_dir = job_dir / "frames"
    poster_path = job_dir / "poster.png"
    scene_html = job_dir / "scene.html"
    request_path = job_dir / "render-input.json"
    request_path.write_text(
        json.dumps({"plan": plan, "capture": capture}, ensure_ascii=False),
        encoding="utf-8",
    )
    video_path = job_dir / "video.mp4"
    try:
        await _notify(progress, 0.01, "Rendering 1080p scenes in bounded chunks")
        await _run_frame_worker(job_dir, progress)
        request_path.unlink(missing_ok=True)
        await _notify(progress, 0.96, "Encoding 1080p video with music")
        try:
            await _encode_video(frames_dir, music_path, video_path, plan, settings)
        finally:
            shutil.rmtree(frames_dir, ignore_errors=True)
    except RenderError:
        shutil.rmtree(frames_dir, ignore_errors=True)
        raise
    return {
        "video": video_path,
        "poster": poster_path,
        "scene_html": scene_html,
    }


async def _frame_worker_main(job_dir: Path) -> None:
    payload = json.loads(
        (job_dir / "render-input.json").read_text(encoding="utf-8")
    )
    plan = payload["plan"]
    capture = payload["capture"]
    settings = load_settings()

    async def emit(fraction: float, message: str) -> None:
        print(
            json.dumps(
                {
                    "type": "progress",
                    "fraction": fraction,
                    "message": message,
                }
            ),
            flush=True,
        )

    html = _build_scene_html(plan, capture, job_dir / "capture")
    await _render_frames(html, plan, job_dir, settings, emit)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--frame-worker":
        try:
            asyncio.run(_frame_worker_main(Path(sys.argv[2])))
        except RenderError as exc:
            print(str(exc), file=sys.stderr)
            raise SystemExit(2) from exc
    else:
        print("Usage: python -m app.services.renderer --frame-worker JOB_DIR")
        raise SystemExit(64)
