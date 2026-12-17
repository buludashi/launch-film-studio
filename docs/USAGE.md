# Local Development and Verification

## Prerequisites

- Python 3.11 or newer
- Node.js 18 or newer
- FFmpeg and ffprobe on `PATH`
- Google Chrome, Chromium, or a Playwright-managed Chromium

## Backend

```bash
cd backend
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/pytest -q
```

Run the API from the repository root so it can find the supplied music:

```bash
cd backend
.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

The default API stores jobs under `data/jobs`. Set `JOBS_DIR` to use a
persistent volume in production.

## Frontend

```bash
cd frontend
npm ci
npm run dev
```

Vite proxies `/api` and `/health` to `http://127.0.0.1:8000`.

Build production assets with:

```bash
npm run build
```

When `FRONTEND_DIST` points to `frontend/dist`, FastAPI serves the compiled
single-page application on the same origin as the API.

## Verification scripts

Run the deterministic backend pipeline against the local Northstar fixture:

```bash
cd backend
.venv/bin/python scripts/smoke_pipeline.py --output-dir /tmp/launch-film-smoke
```

Run the complete browser acceptance test, including video playback and all
three downloads:

```bash
cd frontend
npm run build
cd ../backend
.venv/bin/python scripts/e2e_browser.py --artifacts /tmp/launch-film-browser
```

Test a real public site with production URL protection enabled:

```bash
cd backend
.venv/bin/python scripts/generate_public.py https://basecamp.com/
```

## Environment variables

| Variable | Default | Purpose |
| --- | --- | --- |
| `JOBS_DIR` | `data/jobs` | Persistent job and output directory |
| `MUSIC_DIR` | `assets/music` | Supplied music tracks |
| `FRONTEND_DIST` | `frontend/dist` | Compiled Vue application |
| `ALLOW_PRIVATE_URLS` | `false` | Development-only local fixture testing |
| `CAPTURE_TIMEOUT_MS` | `35000` | Browser navigation timeout |
| `CHROME_EXECUTABLE` | auto-detected | Optional explicit Chrome/Chromium path |
| `FFMPEG_BINARY` | `ffmpeg` | FFmpeg executable |
| `FFPROBE_BINARY` | `ffprobe` | ffprobe executable |

`ALLOW_PRIVATE_URLS` must remain `false` in deployment.

## Deployment

The production service is deployed as one Docker container on Railway with a
persistent volume mounted at `/data`.

```bash
railway up --service launch-film-studio
```

The repository's `railway.json` selects the root `Dockerfile`. The container
listens on `PORT` (Railway injects it, with 8080 as the local default), stores
jobs at `/data/jobs`, and serves both the API and compiled Vue application
from one HTTPS origin.

Production URL:
<https://launch-film-studio-production.up.railway.app>
