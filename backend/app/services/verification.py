from __future__ import annotations

import json
import struct
from pathlib import Path
from typing import Any

from app.core.config import Settings


class VerificationError(RuntimeError):
    """Raised when a generated artifact does not meet the required contract."""


async def _probe(path: Path, settings: Settings) -> dict[str, Any]:
    import asyncio

    process = await asyncio.create_subprocess_exec(
        settings.ffprobe_binary,
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(path),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await process.communicate()
    if process.returncode != 0:
        detail = stderr.decode("utf-8", errors="replace")[-800:]
        raise VerificationError(f"ffprobe could not inspect the video: {detail}")
    try:
        return json.loads(stdout.decode("utf-8"))
    except json.JSONDecodeError as exc:
        raise VerificationError("ffprobe returned invalid JSON.") from exc


def _png_dimensions(path: Path) -> tuple[int, int]:
    header = path.read_bytes()[:24]
    if len(header) < 24 or header[:8] != b"\x89PNG\r\n\x1a\n":
        raise VerificationError("poster.png is not a valid PNG file.")
    width, height = struct.unpack(">II", header[16:24])
    return int(width), int(height)


async def verify_outputs(
    video_path: Path,
    poster_path: Path,
    caption_path: Path,
    settings: Settings,
) -> dict[str, Any]:
    for path, label in (
        (video_path, "video.mp4"),
        (poster_path, "poster.png"),
        (caption_path, "caption.txt"),
    ):
        if not path.exists() or path.stat().st_size < 20:
            raise VerificationError(f"{label} was not created.")

    probe = await _probe(video_path, settings)
    streams = probe.get("streams") or []
    video_streams = [stream for stream in streams if stream.get("codec_type") == "video"]
    audio_streams = [stream for stream in streams if stream.get("codec_type") == "audio"]
    if not video_streams:
        raise VerificationError("video.mp4 has no video stream.")
    if not audio_streams:
        raise VerificationError("video.mp4 has no audio stream.")

    video = video_streams[0]
    if video.get("codec_name") != "h264":
        raise VerificationError(
            f"video.mp4 uses {video.get('codec_name')}; H.264 is required."
        )
    if int(video.get("width") or 0) != 1920 or int(video.get("height") or 0) != 1080:
        raise VerificationError("video.mp4 must be exactly 1920x1080.")
    if video.get("pix_fmt") not in {"yuv420p", "yuvj420p"}:
        raise VerificationError("video.mp4 must use a widely compatible 4:2:0 pixel format.")

    try:
        duration = float((probe.get("format") or {}).get("duration") or 0)
    except (TypeError, ValueError) as exc:
        raise VerificationError("video.mp4 has no readable duration.") from exc
    if not 20.0 <= duration <= 30.0:
        raise VerificationError(
            f"video.mp4 is {duration:.2f} seconds; it must be 20–30 seconds."
        )

    poster_width, poster_height = _png_dimensions(poster_path)
    if (poster_width, poster_height) != (1920, 1080):
        raise VerificationError("poster.png must be exactly 1920x1080.")

    caption = caption_path.read_text(encoding="utf-8").strip()
    if len(caption) < 20:
        raise VerificationError("caption.txt is unexpectedly short.")
    if len(caption) > 1200:
        raise VerificationError("caption.txt is too long for a short social post.")

    return {
        "video": {
            "width": int(video["width"]),
            "height": int(video["height"]),
            "codec": video["codec_name"],
            "pixel_format": video.get("pix_fmt"),
            "duration_seconds": round(duration, 3),
            "audio_codec": audio_streams[0].get("codec_name"),
            "size_bytes": video_path.stat().st_size,
        },
        "poster": {
            "width": poster_width,
            "height": poster_height,
            "size_bytes": poster_path.stat().st_size,
        },
        "caption": {
            "characters": len(caption),
            "size_bytes": caption_path.stat().st_size,
        },
    }
