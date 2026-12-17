from __future__ import annotations

import json
import os
import threading
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.core.schemas import JobRecord


def utc_now() -> str:
    return datetime.now(UTC).isoformat()


class JobStore:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()

    def job_dir(self, job_id: str) -> Path:
        if not job_id or any(char not in "0123456789abcdef" for char in job_id):
            raise ValueError("Invalid job id")
        return self.root / job_id

    def job_file(self, job_id: str) -> Path:
        return self.job_dir(job_id) / "job.json"

    def create(self, url: str) -> JobRecord:
        now = utc_now()
        job_id = uuid.uuid4().hex
        job = JobRecord(
            id=job_id,
            url=url,
            created_at=now,
            updated_at=now,
        )
        directory = self.job_dir(job_id)
        directory.mkdir(parents=True, exist_ok=False)
        self._write(job)
        return job

    def get(self, job_id: str) -> JobRecord | None:
        with self._lock:
            path = self.job_file(job_id)
            if not path.exists():
                return None
            return JobRecord.model_validate_json(path.read_text(encoding="utf-8"))

    def update(self, job_id: str, **changes: Any) -> JobRecord:
        with self._lock:
            job = self.get(job_id)
            if job is None:
                raise KeyError(job_id)
            changes["updated_at"] = utc_now()
            updated = job.model_copy(update=changes)
            self._write(updated)
            return updated

    def list(self, limit: int = 20) -> list[JobRecord]:
        with self._lock:
            jobs: list[JobRecord] = []
            if not self.root.exists():
                return jobs
            for path in self.root.glob("*/job.json"):
                try:
                    jobs.append(
                        JobRecord.model_validate_json(path.read_text(encoding="utf-8"))
                    )
                except (OSError, ValueError):
                    continue
            jobs.sort(key=lambda job: job.created_at, reverse=True)
            return jobs[:limit]

    def mark_interrupted_jobs_failed(self) -> None:
        for job in self.list(limit=10_000):
            if job.status in {"queued", "running"}:
                self.update(
                    job.id,
                    status="failed",
                    stage="failed",
                    message="Generation was interrupted by a server restart",
                    error="The service restarted before this job completed. Please try again.",
                )

    def _write(self, job: JobRecord) -> None:
        directory = self.job_dir(job.id)
        directory.mkdir(parents=True, exist_ok=True)
        destination = directory / "job.json"
        temporary = directory / f"job.{os.getpid()}.{threading.get_ident()}.tmp"
        temporary.write_text(job.model_dump_json(indent=2), encoding="utf-8")
        temporary.replace(destination)

    @staticmethod
    def write_json(path: Path, payload: dict[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(path.suffix + ".tmp")
        temporary.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        temporary.replace(path)
