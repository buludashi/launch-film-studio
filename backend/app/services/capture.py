from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import os
import re
import shutil
import signal
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

from playwright.async_api import (
    Browser,
    BrowserContext,
    Error as PlaywrightError,
    Page,
    Route,
    TimeoutError as PlaywrightTimeoutError,
    async_playwright,
)

from app.core.config import Settings, load_settings
from app.core.urls import UrlSafetyError, validate_url
from app.services.planner import rank_benefit_sections


class CaptureError(RuntimeError):
    """Raised when a website cannot be captured into usable evidence."""

    def __init__(self, message: str, *, retryable: bool = True) -> None:
        super().__init__(message)
        self.retryable = retryable


@dataclass
class CaptureArtifacts:
    data: dict[str, Any]
    directory: Path


VIEWPORT = {"width": 1600, "height": 1000}
CaptureMode = Literal["normal", "lightweight", "minimal"]


def _clean_text(value: str | None, limit: int = 1000) -> str:
    cleaned = re.sub(r"\s+", " ", value or "").strip()
    return cleaned[:limit]


def _page_extraction_script(max_body_text: int) -> str:
    return f"""
    () => {{
      const clean = (value, limit = 500) =>
        String(value || '').replace(/\\s+/g, ' ').trim().slice(0, limit);
      const visible = (element) => {{
        if (!(element instanceof HTMLElement)) return false;
        const style = getComputedStyle(element);
        const rect = element.getBoundingClientRect();
        return (
          style.display !== 'none' &&
          style.visibility !== 'hidden' &&
          Number(style.opacity || 1) > 0.05 &&
          rect.width > 1 &&
          rect.height > 1
        );
      }};
      const inChrome = (element) =>
        Boolean(element.closest('nav, footer, [role="navigation"], [role="contentinfo"]'));
      const absoluteRect = (element) => {{
        const rect = element.getBoundingClientRect();
        return {{
          x: rect.x,
          y: rect.y + window.scrollY,
          width: rect.width,
          height: rect.height
        }};
      }};

      const meta = (selector) => {{
        const node = document.querySelector(selector);
        return clean(node?.getAttribute('content') || '', 600);
      }};

      const headingNodes = [
        ...document.querySelectorAll('h1, h2, h3')
      ].filter((node) => visible(node) && !inChrome(node));

      const headings = [];
      const seenHeadings = new Set();
      headingNodes.forEach((node) => {{
        const text = clean(node.innerText, 180);
        if (text.length < 2 || seenHeadings.has(text)) return;
        seenHeadings.add(text);
        const rect = absoluteRect(node);
        headings.push({{
          level: Number(node.tagName.slice(1)),
          text,
          x: Math.round(rect.x),
          y: Math.round(rect.y),
          width: Math.round(rect.width),
          height: Math.round(rect.height)
        }});
      }});

      const sections = [];
      const seenSections = new Set();
      headingNodes
        .filter((node) => ['H2', 'H3'].includes(node.tagName))
        .forEach((headingNode) => {{
          const heading = clean(headingNode.innerText, 180);
          if (heading.length < 2 || seenSections.has(heading)) return;
          let parent = headingNode.parentElement;
          let body = '';
          for (let depth = 0; depth < 5 && parent && parent !== document.body; depth += 1) {{
            const paragraphs = [...parent.querySelectorAll('p, [class*="description" i]')]
              .filter((node) => visible(node) && !inChrome(node) && !node.contains(headingNode))
              .map((node) => clean(node.innerText, 420))
              .filter((text) => text.length >= 18 && text !== heading);
            if (paragraphs.length) {{
              body = paragraphs[0];
              break;
            }}
            parent = parent.parentElement;
          }}
          if (!body) return;
          const rect = absoluteRect(headingNode);
          seenSections.add(heading);
          sections.push({{
            heading,
            body,
            x: Math.round(rect.x),
            y: Math.round(rect.y)
          }});
        }});
      sections.sort((a, b) => a.y - b.y);

      const ctaNodes = [
        ...document.querySelectorAll(
          'button, a[role="button"], input[type="submit"], a[class*="button" i], a[class*="btn" i], a[class*="cta" i]'
        )
      ].filter((node) => visible(node) && !node.closest('footer'));
      const ctas = [];
      const seenCtas = new Set();
      for (const node of ctaNodes) {{
        let text = '';
        if (node instanceof HTMLInputElement) {{
          text = clean(node.value, 80);
        }} else {{
          text = clean(node.innerText || node.getAttribute('aria-label') || '', 80);
        }}
        if (!text || seenCtas.has(text.toLowerCase())) continue;
        seenCtas.add(text.toLowerCase());
        let href = '';
        if (node instanceof HTMLAnchorElement) href = node.href || '';
        ctas.push({{ text, href }});
        if (ctas.length >= 12) break;
      }}

      const colorMap = new Map();
      const buttonColorMap = new Map();
      const linkColorMap = new Map();
      const fontMap = new Map();
      const bump = (map, value, weight = 1) => {{
        if (!value || value === 'rgba(0, 0, 0, 0)' || value === 'transparent') return;
        map.set(value, (map.get(value) || 0) + weight);
      }};

      const allElements = [...document.querySelectorAll('body *')];
      for (const element of allElements.slice(0, 3000)) {{
        if (!visible(element)) continue;
        const style = getComputedStyle(element);
        const rect = element.getBoundingClientRect();
        const area = Math.min(rect.width * rect.height, 1200000);
        if (area > 1000) bump(colorMap, style.backgroundColor, Math.log10(area + 10));
        bump(fontMap, style.fontFamily, 1);
      }}

      for (const element of ctaNodes) {{
        const style = getComputedStyle(element);
        bump(buttonColorMap, style.backgroundColor, 1);
        bump(buttonColorMap, style.color, 0.7);
      }}
      for (const element of [...document.querySelectorAll('a[href]')].slice(0, 400)) {{
        if (!visible(element) || inChrome(element)) continue;
        bump(linkColorMap, getComputedStyle(element).color, 1);
      }}

      const ranked = (map, limit) =>
        [...map.entries()]
          .sort((a, b) => b[1] - a[1])
          .slice(0, limit)
          .map(([value, count]) => ({{ value, count: Number(count.toFixed(2)) }}));

      const bodyStyle = getComputedStyle(document.body);
      const htmlStyle = getComputedStyle(document.documentElement);
      const themeMeta = document.querySelector('meta[name="theme-color"]');
      const logoNode =
        document.querySelector('header img[alt], nav img[alt], a[class*="logo" i] img[alt]') ||
        document.querySelector('img[class*="logo" i], img[id*="logo" i]');

      return {{
        title: clean(document.title, 240),
        lang: clean(document.documentElement.lang, 20),
        description: clean(
          document.querySelector('meta[name="description"]')?.getAttribute('content') || '',
          700
        ),
        og_title: meta('meta[property="og:title"]'),
        og_description: meta('meta[property="og:description"]'),
        og_site_name: meta('meta[property="og:site_name"]'),
        theme_color: clean(themeMeta?.getAttribute('content') || '', 40),
        logo_alt: clean(logoNode?.getAttribute('alt') || '', 80),
        headings,
        sections,
        ctas,
        body_text: clean(document.body?.innerText || '', {max_body_text}),
        visual: {{
          body_background: htmlStyle.backgroundColor !== 'rgba(0, 0, 0, 0)'
            ? htmlStyle.backgroundColor
            : bodyStyle.backgroundColor,
          body_color: bodyStyle.color,
          backgrounds: ranked(colorMap, 14),
          button_backgrounds: ranked(buttonColorMap, 10),
          link_colors: ranked(linkColorMap, 10),
          fonts: ranked(fontMap, 6)
        }}
      }};
    }}
    """


async def _install_request_guard(
    page: Page,
    *,
    allow_private: bool,
    lightweight: bool,
    minimal: bool = False,
) -> None:
    host_cache: dict[str, bool] = {}

    async def guard(route: Route) -> None:
        request = route.request
        if (
            request.resource_type in {"media", "manifest"}
            or ((lightweight or minimal) and request.resource_type == "font")
            or (minimal and request.resource_type == "image")
        ):
            await route.abort("blockedbyclient")
            return

        url = request.url
        scheme = urlsplit(url).scheme.lower()
        if scheme in {"data", "blob", "about"}:
            await route.continue_()
            return
        if allow_private and scheme in {"http", "https", "file"}:
            await route.continue_()
            return
        if scheme not in {"http", "https"}:
            await route.abort("blockedbyclient")
            return

        host = (urlsplit(url).hostname or "").lower()
        allowed = host_cache.get(host)
        if allowed is None:
            try:
                await validate_url(url, allow_private=False)
                allowed = True
            except UrlSafetyError:
                allowed = False
            host_cache[host] = allowed

        if allowed:
            await route.continue_()
        else:
            await route.abort("blockedbyclient")

    await page.route("**/*", guard)


async def _prepare_page(
    page: Page,
    url: str,
    timeout_ms: int,
    *,
    lightweight: bool = False,
    minimal: bool = False,
) -> None:
    try:
        await page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
    except PlaywrightTimeoutError as exc:
        raise CaptureError(
            "网站加载时间过长，请确认它可以公开访问后重试。"
        ) from exc
    except PlaywrightError as exc:
        raise CaptureError(f"无法打开网站：{exc.message}") from exc

    await page.wait_for_timeout(1000 if minimal else (1100 if lightweight else 800))
    if minimal:
        return
    if not lightweight:
        try:
            await page.wait_for_load_state("networkidle", timeout=3500)
        except PlaywrightTimeoutError:
            pass
        except PlaywrightError as exc:
            raise CaptureError(
                f"页面在加载过程中崩溃，将切换到轻量采集模式：{exc.message}",
                retryable=True,
            ) from exc

    await page.add_style_tag(
        content="""
        [id*="cookie" i], [class*="cookie-banner" i], [class*="cookie-consent" i],
        [id*="consent" i][role="dialog"], [class*="consent-banner" i],
        [aria-label*="cookie" i] {
          display: none !important;
        }
        *, *::before, *::after {
          animation-duration: 0.001ms !important;
          transition-duration: 0.001ms !important;
          scroll-behavior: auto !important;
        }
        """
    )

    page_height = await page.evaluate(
        "Math.max(document.documentElement.scrollHeight, document.body.scrollHeight)"
    )
    scroll_limit = min(
        int(page_height),
        700 if minimal else (1800 if lightweight else 5000),
    )
    for position in range(
        0,
        scroll_limit,
        600 if minimal else (700 if lightweight else 850),
    ):
        await page.evaluate("(y) => window.scrollTo(0, y)", position)
        await page.wait_for_timeout(90 if minimal else (100 if lightweight else 160))
    await page.evaluate("window.scrollTo(0, 0)")
    await page.wait_for_timeout(220 if minimal else (350 if lightweight else 650))


async def _capture_visuals(
    page: Page,
    directory: Path,
    extracted: dict[str, Any],
    *,
    hero_only: bool = False,
) -> list[dict[str, Any]]:
    visuals: list[dict[str, Any]] = []

    hero_path = directory / "hero.jpg"
    await page.screenshot(path=str(hero_path), type="jpeg", quality=91)
    visuals.append(
        {
            "id": "hero",
            "file": "hero.jpg",
            "heading": hero_heading_from_extraction(extracted),
            "label": "Homepage",
            "scroll_y": 0,
        }
    )
    if hero_only:
        visuals.append(
            {
                "id": "section-1",
                "file": "hero.jpg",
                "heading": "",
                "label": "Homepage",
                "scroll_y": 0,
            }
        )
        return visuals

    page_height = int(
        await page.evaluate(
            "Math.max(document.documentElement.scrollHeight, document.body.scrollHeight)"
        )
    )
    max_scroll = max(0, page_height - VIEWPORT["height"])
    candidates: list[tuple[str, float]] = []
    for section in rank_benefit_sections(extracted.get("sections") or []):
        y = float(section.get("y") or 0)
        # Headings near the final viewport may sit slightly below max_scroll.
        # Clamp them to the bottom capture instead of dropping the section.
        if 280 <= y <= max_scroll + 900:
            candidates.append((str(section.get("heading") or ""), y))

    selected: list[tuple[str, int]] = []
    selected_headings: set[str] = set()
    for heading, y in candidates:
        heading_key = re.sub(
            r"[\s.!?:;。！？：；]+", "", heading.casefold()
        )
        if heading_key and heading_key in selected_headings:
            continue
        scroll_y = round(max(0, min(max_scroll, y - 110)))
        if any(
            8 < abs(scroll_y - existing_y) < 420
            for _, existing_y in selected
        ):
            continue
        selected.append((heading, scroll_y))
        if heading_key:
            selected_headings.add(heading_key)
        if len(selected) == 2:
            break

    selected.sort(key=lambda item: item[1])

    if len(selected) < 2 and max_scroll > 500:
        for fraction in (0.36, 0.67):
            scroll_y = round(max_scroll * fraction)
            if not any(abs(scroll_y - existing_y) < 280 for _, existing_y in selected):
                selected.append(("", scroll_y))
            if len(selected) == 2:
                break

    for index, (heading, scroll_y) in enumerate(selected, start=1):
        await page.evaluate("(y) => window.scrollTo(0, y)", scroll_y)
        await page.wait_for_timeout(360)
        filename = f"section-{index}.jpg"
        await page.screenshot(
            path=str(directory / filename),
            type="jpeg",
            quality=91,
        )
        visuals.append(
            {
                "id": f"section-{index}",
                "file": filename,
                "heading": heading,
                "label": heading or f"Page section {index}",
                "scroll_y": scroll_y,
            }
        )

    if len(visuals) == 1:
        visuals.append(
            {
                "id": "section-1",
                "file": "hero.jpg",
                "heading": "",
                "label": "Homepage",
                "scroll_y": 0,
            }
        )

    return visuals


def hero_heading_from_extraction(extracted: dict[str, Any]) -> str:
    """Return the first useful heading, falling back to the document title."""
    for heading in extracted.get("headings") or []:
        text = _clean_text(heading.get("text"), 240)
        if text:
            return text
    return _clean_text(extracted.get("title"), 240)


async def capture_website(
    url: str,
    output_dir: Path,
    settings: Settings,
    *,
    force_lightweight: bool = False,
) -> CaptureArtifacts:
    try:
        validated_url = await validate_url(
            url,
            allow_private=settings.allow_private_urls,
        )
    except UrlSafetyError as exc:
        raise CaptureError(str(exc), retryable=False) from exc

    output_dir.mkdir(parents=True, exist_ok=True)
    modes: list[CaptureMode] = (
        ["lightweight", "minimal"]
        if settings.capture_lightweight or force_lightweight
        else ["normal", "lightweight", "minimal"]
    )
    forced_mode = os.getenv("CAPTURE_FORCE_MODE", "").strip().lower()
    if forced_mode in {"normal", "lightweight", "minimal"}:
        modes = [forced_mode]  # type: ignore[list-item]
    last_error: CaptureError | None = None
    for index, mode in enumerate(modes):
        try:
            return await _run_attempt_process(
                validated_url,
                output_dir,
                settings,
                requested_url=url,
                mode=mode,
            )
        except CaptureError as exc:
            last_error = exc
            if not exc.retryable or index == len(modes) - 1:
                if mode != "normal":
                    raise CaptureError(
                        f"已自动切换兼容采集模式，但仍无法打开该网站：{exc}",
                        retryable=False,
                    ) from exc
                raise
            shutil.rmtree(output_dir, ignore_errors=True)
            output_dir.mkdir(parents=True, exist_ok=True)
            await asyncio.sleep(0.5)
    assert last_error is not None
    raise last_error


async def _run_attempt_process(
    validated_url: str,
    output_dir: Path,
    settings: Settings,
    *,
    requested_url: str,
    mode: CaptureMode,
) -> CaptureArtifacts:
    """Run one browser attempt in its own process group for clean memory release."""
    env = os.environ.copy()
    env["ALLOW_PRIVATE_URLS"] = (
        "true" if settings.allow_private_urls else "false"
    )
    env["CAPTURE_TIMEOUT_MS"] = str(settings.capture_timeout_ms)
    env["MAX_BODY_TEXT"] = str(settings.max_body_text)
    if settings.browser_executable:
        env["CHROME_EXECUTABLE"] = settings.browser_executable
    else:
        env.pop("CHROME_EXECUTABLE", None)

    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "app.services.capture",
        "--attempt",
        validated_url,
        str(output_dir),
        "--requested-url",
        requested_url,
        "--mode",
        mode,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=env,
        start_new_session=os.name == "posix",
    )
    try:
        _, stderr = await process.communicate()
    finally:
        if os.name == "posix":
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(process.pid, signal.SIGKILL)

    if process.returncode == 0:
        capture_path = output_dir / "capture.json"
        if not capture_path.exists():
            raise CaptureError(
                "采集进程已结束，但没有生成采集结果。",
                retryable=False,
            )
        data = json.loads(capture_path.read_text(encoding="utf-8"))
        return CaptureArtifacts(data=data, directory=output_dir)

    detail = stderr.decode("utf-8", errors="replace")
    error_message = f"浏览器采集进程异常退出（退出码 {process.returncode}）"
    retryable = process.returncode == 2
    for line in reversed(detail.splitlines()):
        if line.startswith("CAPTURE_ERROR "):
            payload = json.loads(line.removeprefix("CAPTURE_ERROR "))
            error_message = str(payload.get("message") or error_message)
            retryable = bool(payload.get("retryable", retryable))
            break
        if line.startswith("CAPTURE_INTERNAL_ERROR "):
            payload = json.loads(line.removeprefix("CAPTURE_INTERNAL_ERROR "))
            error_message = f"浏览器采集内部错误：{payload.get('message', '未知错误')}"
            retryable = False
            break
    raise CaptureError(error_message, retryable=retryable)


async def _capture_attempt(
    validated_url: str,
    output_dir: Path,
    settings: Settings,
    *,
    requested_url: str,
    mode: CaptureMode,
) -> CaptureArtifacts:
    output_dir.mkdir(parents=True, exist_ok=True)
    browser: Browser | None = None
    context: BrowserContext | None = None
    lightweight = mode != "normal"
    minimal = mode == "minimal"
    try:
        async with async_playwright() as playwright:
            launch_options: dict[str, Any] = {
                "headless": True,
                "args": [
                    "--disable-background-networking",
                    "--disable-component-update",
                    "--disable-dev-shm-usage",
                    "--disable-extensions",
                    "--disable-gpu",
                    "--hide-scrollbars",
                    "--mute-audio",
                    "--no-sandbox",
                ],
            }
            if settings.browser_executable:
                launch_options["executable_path"] = settings.browser_executable
            browser = await playwright.chromium.launch(**launch_options)
            context = await browser.new_context(
                viewport=VIEWPORT,
                device_scale_factor=1,
                color_scheme="light",
                reduced_motion="reduce",
                ignore_https_errors=True,
                java_script_enabled=not minimal,
                service_workers="block",
                user_agent=(
                    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/131.0.0.0 Safari/537.36"
                ),
            )
            pages = context.pages
            page = pages[0] if pages else await context.new_page()
            page.set_default_timeout(settings.capture_timeout_ms)
            await _install_request_guard(
                page,
                allow_private=settings.allow_private_urls,
                lightweight=lightweight,
                minimal=minimal,
            )
            await _prepare_page(
                page,
                validated_url,
                settings.capture_timeout_ms,
                lightweight=lightweight,
                minimal=minimal,
            )

            final_url = await validate_url(
                page.url,
                allow_private=settings.allow_private_urls,
            )
            return await _persist_loaded_page(
                page,
                output_dir,
                requested_url=requested_url,
                final_url=final_url,
                settings=settings,
                hero_only=minimal,
            )
    except UrlSafetyError as exc:
        raise CaptureError(str(exc), retryable=False) from exc
    except CaptureError:
        raise
    except PlaywrightError as exc:
        raise CaptureError(
            f"浏览器采集失败：{exc.message}",
            retryable=True,
        ) from exc
    finally:
        if context is not None:
            with contextlib.suppress(PlaywrightError):
                await context.close()
        if browser is not None:
            with contextlib.suppress(PlaywrightError):
                await browser.close()


class JobCaptureWriter:
    @staticmethod
    def write(directory: Path, data: dict[str, Any]) -> None:
        (directory / "capture.json").write_text(
            json.dumps(data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )


async def _persist_loaded_page(
    page: Page,
    output_dir: Path,
    *,
    requested_url: str,
    final_url: str,
    settings: Settings,
    hero_only: bool = False,
) -> CaptureArtifacts:
    """Persist a loaded page; shared by the HTTP capture and local fixtures."""
    extracted = await page.evaluate(_page_extraction_script(settings.max_body_text))
    visuals = await _capture_visuals(
        page,
        output_dir,
        extracted,
        hero_only=hero_only,
    )
    data = {
        "requested_url": requested_url,
        "url": final_url,
        "captured_at": await page.evaluate("new Date().toISOString()"),
        "viewport": VIEWPORT,
        "title": _clean_text(extracted.get("title"), 240),
        "lang": _clean_text(extracted.get("lang"), 20),
        "description": _clean_text(extracted.get("description"), 700),
        "og_title": _clean_text(extracted.get("og_title"), 240),
        "og_description": _clean_text(extracted.get("og_description"), 700),
        "og_site_name": _clean_text(extracted.get("og_site_name"), 120),
        "theme_color": _clean_text(extracted.get("theme_color"), 40),
        "logo_alt": _clean_text(extracted.get("logo_alt"), 80),
        "headings": extracted.get("headings") or [],
        "sections": extracted.get("sections") or [],
        "ctas": extracted.get("ctas") or [],
        "body_text": _clean_text(extracted.get("body_text"), settings.max_body_text),
        "visual": extracted.get("visual") or {},
        "visuals": visuals,
    }
    JobCaptureWriter.write(output_dir, data)
    return CaptureArtifacts(data=data, directory=output_dir)


async def _capture_cli(
    validated_url: str,
    output_dir: Path,
    requested_url: str,
    mode: CaptureMode,
) -> None:
    settings = load_settings()
    await _capture_attempt(
        validated_url,
        output_dir,
        settings,
        requested_url=requested_url,
        mode=mode,
    )


def _main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--attempt", nargs=2, metavar=("URL", "OUTPUT_DIR"), required=True)
    parser.add_argument("--requested-url", required=True)
    parser.add_argument(
        "--mode",
        choices=("normal", "lightweight", "minimal"),
        default="normal",
    )
    args = parser.parse_args()
    try:
        asyncio.run(
            _capture_cli(
                args.attempt[0],
                Path(args.attempt[1]),
                args.requested_url,
                args.mode,
            )
        )
    except CaptureError as exc:
        print(
            "CAPTURE_ERROR "
            + json.dumps(
                {"message": str(exc), "retryable": exc.retryable},
                ensure_ascii=False,
            ),
            file=sys.stderr,
            flush=True,
        )
        raise SystemExit(2 if exc.retryable else 3) from exc
    except Exception as exc:
        print(
            "CAPTURE_INTERNAL_ERROR "
            + json.dumps(
                {"message": f"{type(exc).__name__}: {exc}"},
                ensure_ascii=False,
            ),
            file=sys.stderr,
            flush=True,
        )
        raise SystemExit(4) from exc


if __name__ == "__main__":
    _main()
