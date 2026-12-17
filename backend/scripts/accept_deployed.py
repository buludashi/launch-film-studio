"""Run the full launch-film workflow against a deployed public URL."""

from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import time
from pathlib import Path

import httpx
from playwright.async_api import async_playwright

from app.core.config import REPO_ROOT, load_settings


async def run(base_url: str, site_url: str, artifacts: Path, proxy: str | None) -> dict:
    base_url = base_url.rstrip("/")
    if artifacts.exists():
        shutil.rmtree(artifacts)
    artifacts.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    async with httpx.AsyncClient(timeout=30.0) as client:
        health_response = await client.get(f"{base_url}/health")
        health_response.raise_for_status()
        health = health_response.json()

    launch_options = {
        "headless": True,
        "args": ["--no-sandbox"],
    }
    executable = load_settings().browser_executable
    if executable:
        launch_options["executable_path"] = executable
    if proxy:
        launch_options["proxy"] = {"server": proxy}

    console_errors: list[str] = []
    bad_responses: list[str] = []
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
            lambda response: bad_responses.append(f"{response.status} {response.url}")
            if response.status >= 400
            else None,
        )
        await page.goto(base_url, wait_until="networkidle", timeout=45_000)
        await page.locator("#site-url").wait_for()
        await page.locator("#site-url").fill(site_url)
        await page.get_by_role("button", name="生成发布片").click()
        await page.get_by_text("正在生成").wait_for(timeout=30_000)
        await page.screenshot(path=str(artifacts / "generating.png"))
        await page.locator("#screening-result").wait_for(timeout=600_000)
        await page.get_by_text("成片就绪").wait_for()

        metrics = await page.evaluate(
            """async () => {
              const video = document.querySelector('video');
              if (video.readyState < 1) {
                await new Promise((resolve, reject) => {
                  const timer = setTimeout(() => reject(new Error('video timeout')), 20000);
                  video.addEventListener('loadedmetadata', () => {
                    clearTimeout(timer);
                    resolve();
                  }, { once: true });
                });
              }
              const poster = document.querySelector('.poster-image-link img');
              if (!poster.complete || poster.naturalWidth === 0) {
                await new Promise((resolve, reject) => {
                  const timer = setTimeout(() => reject(new Error('poster timeout')), 15000);
                  poster.addEventListener('load', () => {
                    clearTimeout(timer);
                    resolve();
                  }, { once: true });
                  poster.addEventListener('error', () => {
                    clearTimeout(timer);
                    reject(new Error('poster failed to load'));
                  }, { once: true });
                });
              }
              return {
                videoDuration: video.duration,
                videoWidth: video.videoWidth,
                videoHeight: video.videoHeight,
                posterWidth: poster.naturalWidth,
                posterHeight: poster.naturalHeight,
                caption: document.querySelector('.caption-panel blockquote')?.innerText || '',
                heading: document.querySelector('#screening-result h2')?.innerText || '',
                horizontalOverflow: document.documentElement.scrollWidth > window.innerWidth + 1
              };
            }"""
        )
        await page.screenshot(path=str(artifacts / "result.png"), full_page=True)
        links = await page.eval_on_selector_all(
            '#screening-result a[href*="download=true"]',
            "(links) => links.map((link) => link.href)",
        )
        await context.close()
        await browser.close()

    downloads = []
    async with httpx.AsyncClient(timeout=60.0) as client:
        for link in links:
            response = await client.get(link)
            downloads.append(
                {
                    "url": link,
                    "status": response.status_code,
                    "content_type": response.headers.get("content-type"),
                    "disposition": response.headers.get("content-disposition"),
                    "bytes": len(response.content),
                }
            )

    checks = {
        "health_ok": health.get("status") == "ok"
        and health.get("ffmpeg") is True
        and health.get("ffprobe") is True,
        "video_ok": abs(metrics["videoDuration"] - 24.0) < 0.25
        and metrics["videoWidth"] == 1920
        and metrics["videoHeight"] == 1080,
        "poster_ok": metrics["posterWidth"] == 1920
        and metrics["posterHeight"] == 1080,
        "caption_ok": len(metrics["caption"].strip()) >= 30,
        "no_overflow": metrics["horizontalOverflow"] is False,
        "three_downloads": len(downloads) == 3
        and all(
            item["status"] == 200
            and item["bytes"] > 20
            and "attachment" in str(item["disposition"]).lower()
            for item in downloads
        ),
        "no_console_errors": len(console_errors) == 0,
        "no_bad_responses": len(bad_responses) == 0,
    }
    report = {
        "base_url": base_url,
        "site_url": site_url,
        "checks": checks,
        "all_passed": all(checks.values()),
        "elapsed_seconds": round(time.monotonic() - started, 2),
        "health": health,
        "metrics": metrics,
        "downloads": downloads,
        "console_errors": console_errors,
        "bad_responses": bad_responses,
    }
    (artifacts / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if not report["all_passed"]:
        raise SystemExit(1)
    return report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("base_url")
    parser.add_argument("--site-url", default="https://basecamp.com/")
    parser.add_argument("--proxy")
    parser.add_argument(
        "--artifacts",
        type=Path,
        default=REPO_ROOT / "out" / "deployed-acceptance",
    )
    args = parser.parse_args()
    asyncio.run(run(args.base_url, args.site_url, args.artifacts, args.proxy))


if __name__ == "__main__":
    main()
