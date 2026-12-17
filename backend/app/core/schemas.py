from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field, HttpUrl


class CreateJobRequest(BaseModel):
    url: str = Field(min_length=4, max_length=2048)


class JobRecord(BaseModel):
    id: str
    url: str
    status: str = "queued"
    stage: str = "queued"
    progress: int = 0
    message: str = "Waiting to start"
    error: str | None = None
    created_at: str
    updated_at: str
    outputs: dict[str, str] = Field(default_factory=dict)
    result: dict[str, Any] | None = None


class JobResponse(BaseModel):
    id: str
    url: str
    status: str
    stage: str
    progress: int
    message: str
    error: str | None
    created_at: str
    updated_at: str
    outputs: dict[str, str]
    result: dict[str, Any] | None


class HealthResponse(BaseModel):
    status: str
    version: str
    ffmpeg: bool
    ffprobe: bool
    music_tracks: int
