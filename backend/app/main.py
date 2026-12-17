from __future__ import annotations

import logging
import shutil
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.core.config import Settings, load_settings
from app.core.schemas import (
    CreateJobRequest,
    HealthResponse,
    JobResponse,
)
from app.core.urls import UrlSafetyError, validate_url
from app.services.worker import JobWorker, job_output_path
from app.storage.jobs import JobStore


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

MEDIA_TYPES = {
    "video.mp4": "video/mp4",
    "poster.png": "image/png",
    "caption.txt": "text/plain; charset=utf-8",
}


def _binary_available(value: str) -> bool:
    return bool(shutil.which(value) or Path(value).exists())


def create_app(settings: Settings | None = None) -> FastAPI:
    runtime = settings or load_settings()
    store = JobStore(runtime.jobs_dir)
    worker = JobWorker(store, runtime)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        store.mark_interrupted_jobs_failed()
        await worker.start()
        logger.info("Launch Film Studio API started; jobs=%s", runtime.jobs_dir)
        try:
            yield
        finally:
            await worker.stop()

    app = FastAPI(
        title="Launch Film Studio",
        version="0.1.0",
        lifespan=lifespan,
    )
    app.state.settings = runtime
    app.state.store = store
    app.state.worker = worker

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:5173",
            "http://127.0.0.1:5173",
        ],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/health", response_model=HealthResponse)
    async def health() -> HealthResponse:
        tracks = (
            len(list(runtime.music_dir.glob("*.wav")))
            if runtime.music_dir.exists()
            else 0
        )
        return HealthResponse(
            status="ok",
            version=app.version,
            ffmpeg=_binary_available(runtime.ffmpeg_binary),
            ffprobe=_binary_available(runtime.ffprobe_binary),
            music_tracks=tracks,
        )

    @app.get("/api/jobs", response_model=list[JobResponse])
    async def list_jobs(
        limit: int = Query(default=20, ge=1, le=50),
    ) -> list[JobResponse]:
        return [
            JobResponse.model_validate(job.model_dump())
            for job in store.list(limit=limit)
        ]

    @app.post("/api/jobs", response_model=JobResponse, status_code=201)
    async def create_job(payload: CreateJobRequest) -> JobResponse:
        try:
            normalized = await validate_url(
                payload.url,
                allow_private=runtime.allow_private_urls,
            )
        except UrlSafetyError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        job = store.create(normalized)
        worker.submit(job.id)
        return JobResponse.model_validate(job.model_dump())

    @app.get("/api/jobs/{job_id}", response_model=JobResponse)
    async def get_job(job_id: str) -> JobResponse:
        try:
            job = store.get(job_id)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail="Job not found.") from exc
        if job is None:
            raise HTTPException(status_code=404, detail="Job not found.")
        return JobResponse.model_validate(job.model_dump())

    @app.get("/api/jobs/{job_id}/files/{filename}")
    async def get_job_file(
        job_id: str,
        filename: str,
        download: bool = Query(default=False),
    ) -> FileResponse:
        try:
            job = store.get(job_id)
            path = job_output_path(store.job_dir(job_id), filename)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail="File not found.") from exc
        if job is None or job.status != "succeeded" or not path.exists():
            raise HTTPException(status_code=404, detail="File not found.")

        media_type = MEDIA_TYPES[filename]
        if download:
            return FileResponse(
                path,
                media_type=media_type,
                filename=filename,
                content_disposition_type="attachment",
            )
        return FileResponse(path, media_type=media_type)

    if runtime.frontend_dist.exists():
        assets_dir = runtime.frontend_dist / "assets"
        if assets_dir.exists():
            app.mount(
                "/assets",
                StaticFiles(directory=assets_dir),
                name="frontend-assets",
            )

        @app.get("/{full_path:path}", include_in_schema=False)
        async def serve_frontend(full_path: str) -> FileResponse:
            if full_path.startswith(("api/", "health")):
                raise HTTPException(status_code=404, detail="Not found.")
            candidate = (runtime.frontend_dist / full_path).resolve()
            root = runtime.frontend_dist.resolve()
            if (
                full_path
                and candidate.is_relative_to(root)
                and candidate.is_file()
            ):
                return FileResponse(candidate)
            index_path = runtime.frontend_dist / "index.html"
            if not index_path.exists():
                raise HTTPException(status_code=404, detail="Frontend not built.")
            return FileResponse(index_path)

    return app


app = create_app()
