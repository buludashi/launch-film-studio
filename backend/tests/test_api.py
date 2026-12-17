from pathlib import Path

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app


def make_settings(tmp_path: Path) -> Settings:
    return Settings(
        jobs_dir=tmp_path / "jobs",
        music_dir=tmp_path / "music",
        frontend_dist=tmp_path / "dist",
        allow_private_urls=False,
        ffmpeg_binary="ffmpeg",
        ffprobe_binary="ffprobe",
        browser_executable=None,
        capture_timeout_ms=1000,
        max_body_text=2000,
    )


def test_health_and_validation(tmp_path: Path) -> None:
    app = create_app(make_settings(tmp_path))
    with TestClient(app) as client:
        response = client.get("/health")
        assert response.status_code == 200
        assert response.json()["status"] == "ok"

        blocked = client.post("/api/jobs", json={"url": "http://127.0.0.1:8000"})
        assert blocked.status_code == 400
        assert "private" in blocked.json()["detail"].lower()

        jobs = client.get("/api/jobs")
        assert jobs.status_code == 200
        assert jobs.json() == []
