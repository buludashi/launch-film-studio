from __future__ import annotations

import os
import shutil
from dataclasses import dataclass
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[3]


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    jobs_dir: Path
    music_dir: Path
    frontend_dist: Path
    allow_private_urls: bool
    ffmpeg_binary: str
    ffprobe_binary: str
    browser_executable: str | None
    capture_timeout_ms: int
    max_body_text: int
    capture_lightweight: bool = False


def find_browser_executable() -> str | None:
    configured = os.getenv("CHROME_EXECUTABLE")
    if configured and Path(configured).exists():
        return configured

    candidates = [
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/usr/bin/chromium",
        "/usr/bin/chromium-browser",
        "/usr/bin/google-chrome",
    ]
    for candidate in candidates:
        if Path(candidate).exists():
            return candidate
    return None


def load_settings() -> Settings:
    return Settings(
        jobs_dir=Path(os.getenv("JOBS_DIR", REPO_ROOT / "data" / "jobs")),
        music_dir=Path(os.getenv("MUSIC_DIR", REPO_ROOT / "assets" / "music")),
        frontend_dist=Path(
            os.getenv("FRONTEND_DIST", REPO_ROOT / "frontend" / "dist")
        ),
        allow_private_urls=_env_bool("ALLOW_PRIVATE_URLS", False),
        ffmpeg_binary=os.getenv("FFMPEG_BINARY")
        or shutil.which("ffmpeg")
        or "ffmpeg",
        ffprobe_binary=os.getenv("FFPROBE_BINARY")
        or shutil.which("ffprobe")
        or "ffprobe",
        browser_executable=find_browser_executable(),
        capture_timeout_ms=int(os.getenv("CAPTURE_TIMEOUT_MS", "35000")),
        max_body_text=int(os.getenv("MAX_BODY_TEXT", "18000")),
        capture_lightweight=_env_bool("CAPTURE_LIGHTWEIGHT", False),
    )


settings = load_settings()
