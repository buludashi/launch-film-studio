"""Run the complete backend pipeline against a local, purpose-built fixture site."""

from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import time
from pathlib import Path

from playwright.async_api import async_playwright

from app.core.config import REPO_ROOT, load_settings
from app.services.capture import _persist_loaded_page, _prepare_page
from app.services.planner import caption_from_plan, plan_from_capture
from app.services.renderer import render_video
from app.services.verification import verify_outputs
from app.storage.jobs import JobStore


async def run_smoke(*, keep_output: Path | None) -> dict:
    fixture = REPO_ROOT / "backend" / "tests" / "fixtures" / "northstar.html"
    url = "https://northstar.example/"
    base = load_settings()
    jobs_dir = keep_output if keep_output else REPO_ROOT / "data" / "smoke-jobs"
    if jobs_dir.exists() and keep_output is None:
        shutil.rmtree(jobs_dir)
    settings = type(base)(
        jobs_dir=jobs_dir,
        music_dir=base.music_dir,
        frontend_dist=base.frontend_dist,
        allow_private_urls=True,
        ffmpeg_binary=base.ffmpeg_binary,
        ffprobe_binary=base.ffprobe_binary,
        browser_executable=base.browser_executable,
        capture_timeout_ms=35000,
        max_body_text=18000,
    )
    store = JobStore(jobs_dir)
    started = time.monotonic()
    job = store.create(url)
    job_dir = store.job_dir(job.id)
    async with async_playwright() as playwright:
        launch_options = {"headless": True}
        if settings.browser_executable:
            launch_options["executable_path"] = settings.browser_executable
        browser = await playwright.chromium.launch(**launch_options)
        try:
            context = await browser.new_context(
                viewport={"width": 1600, "height": 1000},
                device_scale_factor=1,
                color_scheme="light",
                reduced_motion="reduce",
                ignore_https_errors=True,
            )
            page = await context.new_page()
            await _prepare_page(page, fixture.as_uri(), 35000)
            captured = await _persist_loaded_page(
                page,
                job_dir / "capture",
                requested_url=str(fixture),
                final_url=url,
                settings=settings,
            )
            captured.data["ctas"] = [
                {
                    **cta,
                    "href": url
                    if str(cta.get("href") or "").startswith("file:")
                    else cta.get("href"),
                }
                for cta in captured.data.get("ctas") or []
            ]
            await context.close()
        finally:
            await browser.close()

    plan = plan_from_capture(captured.data)
    caption = caption_from_plan(plan)
    (job_dir / "plan.json").write_text(
        json.dumps(plan, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (job_dir / "caption.txt").write_text(caption, encoding="utf-8")
    rendered = await render_video(plan, captured.data, job_dir, settings)
    verification = await verify_outputs(
        rendered["video"],
        rendered["poster"],
        job_dir / "caption.txt",
        settings,
    )
    elapsed = round(time.monotonic() - started, 2)
    report = {
        "job_id": job.id,
        "status": "succeeded",
        "elapsed_seconds": elapsed,
        "job_dir": str(job_dir),
        "verification": verification,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--output-dir",
        type=Path,
        help="Keep the complete job directory at this path.",
    )
    args = parser.parse_args()
    asyncio.run(run_smoke(keep_output=args.output_dir))


if __name__ == "__main__":
    main()
