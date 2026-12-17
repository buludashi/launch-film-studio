FROM node:20-bookworm-slim AS frontend-builder

WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build


FROM python:3.12-slim-bookworm AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    JOBS_DIR=/data/jobs \
    MUSIC_DIR=/app/assets/music \
    FRONTEND_DIST=/app/frontend/dist

WORKDIR /app/backend
COPY backend/ /app/backend/
RUN pip install --upgrade pip && \
    pip install . && \
    apt-get update && \
    apt-get install -y --no-install-recommends \
      ffmpeg \
      fonts-dejavu-core \
      fonts-noto-cjk \
      libatomic1 && \
    playwright install --with-deps chromium && \
    rm -rf /var/lib/apt/lists/*

COPY --from=frontend-builder /build/frontend/dist /app/frontend/dist
COPY assets/music /app/assets/music

RUN mkdir -p /data/jobs && \
    useradd --create-home --shell /bin/bash studio && \
    chown -R studio:studio /data /app

USER studio
EXPOSE 8080

CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8080} --workers 1"]
