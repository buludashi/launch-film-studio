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
        raise VerificationError(f"ffprobe 无法检查视频：{detail}")
    try:
        return json.loads(stdout.decode("utf-8"))
    except json.JSONDecodeError as exc:
        raise VerificationError("ffprobe 返回了无效的 JSON。") from exc


def _png_dimensions(path: Path) -> tuple[int, int]:
    header = path.read_bytes()[:24]
    if len(header) < 24 or header[:8] != b"\x89PNG\r\n\x1a\n":
        raise VerificationError("poster.png 不是有效的 PNG 文件。")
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
            raise VerificationError(f"{label} 未成功生成。")

    probe = await _probe(video_path, settings)
    streams = probe.get("streams") or []
    video_streams = [stream for stream in streams if stream.get("codec_type") == "video"]
    audio_streams = [stream for stream in streams if stream.get("codec_type") == "audio"]
    if not video_streams:
        raise VerificationError("video.mp4 缺少视频流。")
    if not audio_streams:
        raise VerificationError("video.mp4 缺少音轨。")

    video = video_streams[0]
    if video.get("codec_name") != "h264":
        raise VerificationError(
            f"video.mp4 使用 {video.get('codec_name')} 编码，要求使用 H.264。"
        )
    if int(video.get("width") or 0) != 1920 or int(video.get("height") or 0) != 1080:
        raise VerificationError("video.mp4 必须为 1920×1080。")
    if video.get("pix_fmt") != "yuv420p":
        raise VerificationError("video.mp4 必须使用兼容性良好的 4:2:0 像素格式。")

    try:
        duration = float((probe.get("format") or {}).get("duration") or 0)
    except (TypeError, ValueError) as exc:
        raise VerificationError("无法读取 video.mp4 的时长。") from exc
    if not 20.0 <= duration <= 30.0:
        raise VerificationError(
            f"video.mp4 时长为 {duration:.2f} 秒，要求为 20–30 秒。"
        )

    poster_width, poster_height = _png_dimensions(poster_path)
    if (poster_width, poster_height) != (1920, 1080):
        raise VerificationError("poster.png 必须为 1920×1080。")

    caption = caption_path.read_text(encoding="utf-8").strip()
    if len(caption) < 20:
        raise VerificationError("caption.txt 内容过短。")
    if len(caption) > 1200:
        raise VerificationError("caption.txt 超过社交媒体短文案的长度限制。")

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
