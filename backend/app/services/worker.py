from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from app.core.config import Settings
from app.services.capture import CaptureError, capture_website
from app.services.planner import caption_from_plan, plan_from_capture
from app.services.renderer import RenderError, render_video
from app.services.verification import VerificationError, verify_outputs
from app.storage.jobs import JobStore


logger = logging.getLogger(__name__)


class JobWorker:
    """A single-process serial worker backed by the persistent job directory."""

    def __init__(self, store: JobStore, settings: Settings) -> None:
        self.store = store
        self.settings = settings
        self.queue: asyncio.Queue[str] = asyncio.Queue()
        self._task: asyncio.Task[None] | None = None

    async def start(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._run(), name="launch-film-worker")

    async def stop(self) -> None:
        if self._task is None:
            return
        self._task.cancel()
        try:
            await self._task
        except asyncio.CancelledError:
            pass
        self._task = None

    def submit(self, job_id: str) -> None:
        self.queue.put_nowait(job_id)

    async def _run(self) -> None:
        while True:
            job_id = await self.queue.get()
            try:
                await self._process(job_id)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # pragma: no cover - last-resort guard
                logger.exception("Unhandled failure for job %s", job_id)
                try:
                    self.store.update(
                        job_id,
                        status="failed",
                        stage="failed",
                        message="Generation failed unexpectedly",
                        error="The film could not be generated. Please try again.",
                    )
                except KeyError:
                    pass
                logger.debug("Worker exception type: %s", type(exc).__name__)
            finally:
                self.queue.task_done()

    async def _progress(
        self,
        job_id: str,
        *,
        stage: str,
        progress: int,
        message: str,
    ) -> None:
        self.store.update(
            job_id,
            status="running",
            stage=stage,
            progress=max(0, min(100, progress)),
            message=message,
            error=None,
        )

    async def _process(self, job_id: str) -> None:
        job = self.store.get(job_id)
        if job is None:
            return
        job_dir = self.store.job_dir(job_id)
        capture_dir = job_dir / "capture"

        try:
            await self._progress(
                job_id,
                stage="capturing",
                progress=10,
                message="Opening the site and collecting its story",
            )
            captured = await capture_website(
                job.url,
                capture_dir,
                self.settings,
            )
            if not captured.data.get("title") and not captured.data.get("headings"):
                raise CaptureError(
                    "The page loaded but did not expose readable product content."
                )

            await self._progress(
                job_id,
                stage="planning",
                progress=28,
                message="Turning the site into a five-scene story",
            )
            plan = plan_from_capture(captured.data)
            caption = caption_from_plan(plan)
            caption_path = job_dir / "caption.txt"
            caption_path.write_text(caption, encoding="utf-8")
            JobStore.write_json(job_dir / "plan.json", plan)

            async def render_progress(fraction: float, message: str) -> None:
                if fraction < 0.95:
                    stage = "rendering"
                    progress = 42 + round(max(0.0, fraction) * 46)
                else:
                    stage = "encoding"
                    progress = 90
                self.store.update(
                    job_id,
                    status="running",
                    stage=stage,
                    progress=max(42, min(92, progress)),
                    message=message,
                    error=None,
                )

            await self._progress(
                job_id,
                stage="rendering",
                progress=42,
                message="Directing the 1080p launch film",
            )
            rendered = await render_video(
                plan,
                captured.data,
                job_dir,
                self.settings,
                progress=render_progress,
            )
            await self._progress(
                job_id,
                stage="verifying",
                progress=94,
                message="Checking the video, poster, and caption",
            )
            verification = await verify_outputs(
                rendered["video"],
                rendered["poster"],
                caption_path,
                self.settings,
            )
            outputs = {
                "video": f"/api/jobs/{job_id}/files/video.mp4",
                "poster": f"/api/jobs/{job_id}/files/poster.png",
                "caption": f"/api/jobs/{job_id}/files/caption.txt",
            }
            result = {
                "product_name": plan["product"]["name"],
                "tagline": plan["product"]["tagline"],
                "domain": plan["product"]["domain"],
                "music": plan["music"],
                "caption": caption,
                "verification": verification,
            }
            self.store.update(
                job_id,
                status="succeeded",
                stage="complete",
                progress=100,
                message="Your launch film is ready",
                error=None,
                outputs=outputs,
                result=result,
            )
        except (CaptureError, RenderError, VerificationError) as exc:
            logger.warning("Job %s failed: %s", job_id, exc)
            self.store.update(
                job_id,
                status="failed",
                stage="failed",
                message="Generation could not be completed",
                error=str(exc),
            )
        except Exception:
            logger.exception("Job %s failed with an unexpected error", job_id)
            self.store.update(
                job_id,
                status="failed",
                stage="failed",
                message="Generation could not be completed",
                error="An unexpected error interrupted generation. Please try again.",
            )


def job_output_path(job_dir: Path, filename: str) -> Path:
    allowed = {"video.mp4", "poster.png", "caption.txt"}
    if filename not in allowed:
        raise ValueError("Invalid output filename")
    return job_dir / filename
