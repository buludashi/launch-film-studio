"""Browser-level acceptance test for the compiled app and full generation flow."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import socket
import subprocess
import sys
import time
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

import httpx
from playwright.async_api import async_playwright

from app.core.config import REPO_ROOT, load_settings


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        del format, args


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


async def wait_for_server(base_url: str, timeout: float = 25.0) -> dict:
    deadline = time.monotonic() + timeout
    last_error = None
    async with httpx.AsyncClient(timeout=3.0) as client:
        while time.monotonic() < deadline:
            try:
                response = await client.get(f"{base_url}/health")
                if response.status_code == 200:
                    return response.json()
            except httpx.HTTPError as exc:
                last_error = exc
            await asyncio.sleep(0.4)
    raise RuntimeError(f"The app server did not become healthy: {last_error}")


async def run_e2e(*, artifacts_dir: Path, keep_jobs: bool) -> dict:
    frontend_dist = REPO_ROOT / "frontend" / "dist"
    if not (frontend_dist / "index.html").exists():
        raise RuntimeError("Build the frontend before running the browser test.")

    fixture_dir = REPO_ROOT / "backend" / "tests" / "fixtures"
    fixture_server = ThreadingHTTPServer(
        ("127.0.0.1", 0),
        partial(QuietHandler, directory=str(fixture_dir)),
    )
    fixture_thread = Thread(target=fixture_server.serve_forever, daemon=True)
    fixture_thread.start()
    fixture_port = fixture_server.server_address[1]
    fixture_url = f"http://127.0.0.1:{fixture_port}/northstar.html"

    port = free_port()
    base_url = f"http://127.0.0.1:{port}"
    jobs_dir = REPO_ROOT / "data" / "e2e-jobs"
    if jobs_dir.exists():
        shutil.rmtree(jobs_dir)
    jobs_dir.mkdir(parents=True, exist_ok=True)
    artifacts_dir.mkdir(parents=True, exist_ok=True)

    base_settings = load_settings()
    env = os.environ.copy()
    env.update(
        {
            "ALLOW_PRIVATE_URLS": "true",
            "JOBS_DIR": str(jobs_dir),
            "FRONTEND_DIST": str(frontend_dist),
            "MUSIC_DIR": str(base_settings.music_dir),
        }
    )
    server = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--workers",
            "1",
        ],
        cwd=REPO_ROOT / "backend",
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )

    console_errors: list[str] = []
    bad_responses: list[str] = []
    started = time.monotonic()
    try:
        health = await wait_for_server(base_url)
        launch_options = {"headless": True, "args": ["--no-sandbox"]}
        if base_settings.browser_executable:
            launch_options["executable_path"] = base_settings.browser_executable

        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(**launch_options)
            context = await browser.new_context(
                viewport={"width": 1440, "height": 980},
                color_scheme="light",
                reduced_motion="reduce",
            )
            page = await context.new_page()
            page.on(
                "console",
                lambda message: console_errors.append(message.text)
                if message.type == "error"
                else None,
            )
            page.on(
                "response",
                lambda response: bad_responses.append(
                    f"{response.status} {response.url}"
                )
                if response.status >= 400
                else None,
            )

            await page.goto(base_url, wait_until="networkidle")
            await page.get_by_role("heading", name="把你的网站").wait_for()
            idle_metrics = await page.evaluate(
                """() => ({
                  title: document.title,
                  width: window.innerWidth,
                  scrollWidth: document.documentElement.scrollWidth,
                  hasForm: Boolean(document.querySelector('#site-url')),
                  fontLoaded: document.fonts.check('16px Manrope')
                })"""
            )
            await page.screenshot(
                path=str(artifacts_dir / "ui-idle.png"),
                full_page=True,
            )

            await page.locator("#site-url").fill(fixture_url)
            await page.get_by_role("button", name="生成发布片").click()
            await page.get_by_text("正在生成").wait_for(timeout=20_000)
            await page.screenshot(path=str(artifacts_dir / "ui-generating.png"))

            await page.locator("#screening-result").wait_for(timeout=180_000)
            await page.get_by_text("成片就绪").wait_for()
            result_metrics = await page.evaluate(
                """async () => {
                  const video = document.querySelector('video');
                  if (!video) throw new Error('No video element');
                  if (video.readyState < 1) {
                    await new Promise((resolve, reject) => {
                      const timer = setTimeout(
                        () => reject(new Error('Video metadata timeout')),
                        15000
                      );
                      video.addEventListener('loadedmetadata', () => {
                        clearTimeout(timer);
                        resolve();
                      }, { once: true });
                    });
                  }
                  const poster = document.querySelector('.poster-image-link img');
                  if (!poster.complete || poster.naturalWidth === 0) {
                    await new Promise((resolve, reject) => {
                      const timer = setTimeout(
                        () => reject(new Error('Poster image timeout')),
                        15000
                      );
                      poster.addEventListener('load', () => {
                        clearTimeout(timer);
                        resolve();
                      }, { once: true });
                      poster.addEventListener('error', () => {
                        clearTimeout(timer);
                        reject(new Error('Poster image failed'));
                      }, { once: true });
                    });
                  }
                  return {
                    videoReadyState: video.readyState,
                    videoDuration: video.duration,
                    videoWidth: video.videoWidth,
                    videoHeight: video.videoHeight,
                    posterComplete: poster.complete,
                    posterWidth: poster.naturalWidth,
                    posterHeight: poster.naturalHeight,
                    captionText: document.querySelector('.caption-panel blockquote')?.innerText || '',
                    resultHeading: document.querySelector('#screening-result h2')?.innerText || '',
                    downloadCount: document.querySelectorAll(
                      '#screening-result a[href*="download=true"]'
                    ).length,
                    scrollWidth: document.documentElement.scrollWidth,
                    innerWidth: window.innerWidth
                  };
                }"""
            )
            await page.screenshot(
                path=str(artifacts_dir / "ui-result.png"),
                full_page=True,
            )

            result_links = await page.eval_on_selector_all(
                '#screening-result a[href*="download=true"]',
                "(links) => links.map((link) => link.href)",
            )
            downloads = []
            async with httpx.AsyncClient(timeout=30.0) as client:
                for link in result_links:
                    response = await client.get(link)
                    downloads.append(
                        {
                            "url": link,
                            "status": response.status_code,
                            "content_type": response.headers.get("content-type"),
                            "disposition": response.headers.get(
                                "content-disposition"
                            ),
                            "bytes": len(response.content),
                        }
                    )

            mobile = await browser.new_context(
                viewport={"width": 390, "height": 844},
                color_scheme="light",
                reduced_motion="reduce",
            )
            mobile_page = await mobile.new_page()
            await mobile_page.goto(base_url, wait_until="networkidle")
            mobile_metrics = await mobile_page.evaluate(
                """() => ({
                  innerWidth: window.innerWidth,
                  scrollWidth: document.documentElement.scrollWidth,
                  formVisible: Boolean(document.querySelector('#site-url'))
                })"""
            )
            await mobile_page.screenshot(
                path=str(artifacts_dir / "ui-mobile.png"),
                full_page=True,
            )
            await mobile.close()
            await context.close()
            await browser.close()

        checks = {
            "health_ok": health.get("status") == "ok"
            and health.get("ffmpeg") is True
            and health.get("ffprobe") is True,
            "title_ok": idle_metrics["title"] == "发布片工作室",
            "font_loaded": idle_metrics["fontLoaded"] is True,
            "desktop_no_overflow": idle_metrics["scrollWidth"]
            <= idle_metrics["width"] + 1,
            "video_metadata_ok": abs(result_metrics["videoDuration"] - 24.0) < 0.2
            and result_metrics["videoWidth"] == 1920
            and result_metrics["videoHeight"] == 1080,
            "poster_ok": result_metrics["posterComplete"] is True
            and result_metrics["posterWidth"] == 1920
            and result_metrics["posterHeight"] == 1080,
            "caption_specific": "Northstar Analytics"
            in result_metrics["captionText"],
            "three_downloads": len(downloads) == 3
            and all(
                item["status"] == 200
                and item["bytes"] > 20
                and "attachment"
                in str(item["disposition"]).lower()
                for item in downloads
            ),
            "mobile_no_overflow": mobile_metrics["scrollWidth"]
            <= mobile_metrics["innerWidth"] + 1,
            "no_console_errors": len(console_errors) == 0,
            "no_bad_responses": len(bad_responses) == 0,
        }
        report = {
            "checks": checks,
            "all_passed": all(checks.values()),
            "elapsed_seconds": round(time.monotonic() - started, 2),
            "health": health,
            "idle": idle_metrics,
            "result": result_metrics,
            "downloads": downloads,
            "mobile": mobile_metrics,
            "console_errors": console_errors,
            "bad_responses": bad_responses,
            "artifacts": str(artifacts_dir),
        }
        (artifacts_dir / "report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(json.dumps(report, ensure_ascii=False, indent=2))
        if not report["all_passed"]:
            raise SystemExit(1)
        return report
    finally:
        fixture_server.shutdown()
        fixture_server.server_close()
        server.terminate()
        try:
            server.wait(timeout=8)
        except subprocess.TimeoutExpired:
            server.kill()
        if not keep_jobs and jobs_dir.exists():
            shutil.rmtree(jobs_dir, ignore_errors=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--artifacts",
        type=Path,
        default=REPO_ROOT / "out" / "browser-test",
    )
    parser.add_argument("--keep-jobs", action="store_true")
    args = parser.parse_args()
    asyncio.run(
        run_e2e(
            artifacts_dir=args.artifacts,
            keep_jobs=args.keep_jobs,
        )
    )


if __name__ == "__main__":
    main()
