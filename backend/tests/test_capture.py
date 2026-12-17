from pathlib import Path

import pytest

import app.services.capture as capture_module
from app.core.config import Settings
from app.services.capture import (
    CaptureArtifacts,
    CaptureError,
    capture_website,
    hero_heading_from_extraction,
)


def make_settings(tmp_path: Path) -> Settings:
    return Settings(
        jobs_dir=tmp_path / "jobs",
        music_dir=tmp_path / "music",
        frontend_dist=tmp_path / "dist",
        allow_private_urls=True,
        ffmpeg_binary="ffmpeg",
        ffprobe_binary="ffprobe",
        browser_executable=None,
        capture_timeout_ms=1000,
        max_body_text=2000,
    )


def test_hero_heading_falls_back_to_title_when_page_has_no_headings() -> None:
    assert (
        hero_heading_from_extraction(
            {
                "title": "百度一下，你就知道",
                "headings": [],
            }
        )
        == "百度一下，你就知道"
    )


def test_hero_heading_prefers_first_non_empty_heading() -> None:
    assert (
        hero_heading_from_extraction(
            {
                "title": "Fallback title",
                "headings": [
                    {"text": "   "},
                    {"text": "真实产品标题"},
                ],
            }
        )
        == "真实产品标题"
    )


@pytest.mark.asyncio
async def test_capture_retries_a_crashed_page_in_lightweight_mode(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    calls: list[str] = []

    async def fake_attempt_process(
        validated_url: str,
        output_dir: Path,
        settings: Settings,
        *,
        requested_url: str,
        mode: str,
    ) -> CaptureArtifacts:
        del validated_url, settings, requested_url
        calls.append(mode)
        if mode == "normal":
            raise CaptureError("page crashed", retryable=True)
        return CaptureArtifacts(
            data={"title": "淘宝"},
            directory=output_dir,
        )

    monkeypatch.setattr(capture_module, "_run_attempt_process", fake_attempt_process)
    result = await capture_website(
        "http://127.0.0.1:8765/",
        tmp_path / "capture",
        make_settings(tmp_path),
    )

    assert calls == ["normal", "lightweight"]
    assert result.data["title"] == "淘宝"


@pytest.mark.asyncio
async def test_capture_does_not_retry_non_retryable_errors(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    calls: list[str] = []

    async def fake_attempt_process(
        validated_url: str,
        output_dir: Path,
        settings: Settings,
        *,
        requested_url: str,
        mode: str,
    ) -> CaptureArtifacts:
        del validated_url, output_dir, settings, requested_url
        calls.append(mode)
        raise CaptureError("blocked redirect", retryable=False)

    monkeypatch.setattr(capture_module, "_run_attempt_process", fake_attempt_process)
    with pytest.raises(CaptureError, match="blocked redirect"):
        await capture_website(
            "http://127.0.0.1:8765/",
            tmp_path / "capture",
            make_settings(tmp_path),
        )

    assert calls == ["normal"]


@pytest.mark.asyncio
async def test_capture_uses_minimal_mode_when_lightweight_also_crashes(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    calls: list[str] = []

    async def fake_attempt_process(
        validated_url: str,
        output_dir: Path,
        settings: Settings,
        *,
        requested_url: str,
        mode: str,
    ) -> CaptureArtifacts:
        del validated_url, settings, requested_url
        calls.append(mode)
        if mode != "minimal":
            raise CaptureError("target crashed", retryable=True)
        return CaptureArtifacts(data={"title": "淘宝"}, directory=output_dir)

    monkeypatch.setattr(capture_module, "_run_attempt_process", fake_attempt_process)
    result = await capture_website(
        "http://127.0.0.1:8765/",
        tmp_path / "capture",
        make_settings(tmp_path),
    )

    assert calls == ["normal", "lightweight", "minimal"]
    assert result.data["title"] == "淘宝"
