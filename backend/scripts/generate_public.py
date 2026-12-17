"""Generate one film for a real public URL with production URL safety enabled."""

from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import time
from pathlib import Path

from app.core.config import REPO_ROOT, load_settings
from app.services.worker import JobWorker
from app.storage.jobs import JobStore


async def run(url: str, output_dir: Path | None) -> dict:
    base = load_settings()
    jobs_dir = output_dir or (REPO_ROOT / "data" / "public-test-jobs")
    if jobs_dir.exists():
        shutil.rmtree(jobs_dir)
    jobs_dir.mkdir(parents=True, exist_ok=True)
    settings = type(base)(
        jobs_dir=jobs_dir,
        music_dir=base.music_dir,
        frontend_dist=base.frontend_dist,
        allow_private_urls=False,
        ffmpeg_binary=base.ffmpeg_binary,
        ffprobe_binary=base.ffprobe_binary,
        browser_executable=base.browser_executable,
        capture_timeout_ms=40000,
        max_body_text=18000,
        capture_lightweight=base.capture_lightweight,
    )
    store = JobStore(jobs_dir)
    worker = JobWorker(store, settings)
    job = store.create(url)
    started = time.monotonic()
    await worker._process(job.id)
    finished = store.get(job.id)
    assert finished is not None
    report = {
        "job_id": job.id,
        "url": url,
        "status": finished.status,
        "error": finished.error,
        "elapsed_seconds": round(time.monotonic() - started, 2),
        "job_dir": str(store.job_dir(job.id)),
        "result": finished.result,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("url")
    parser.add_argument("--output-dir", type=Path)
    args = parser.parse_args()
    report = asyncio.run(run(args.url, args.output_dir))
    if report["status"] != "succeeded":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
