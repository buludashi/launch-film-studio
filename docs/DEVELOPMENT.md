# Launch Film Studio Development Plan

## 1. Goal

Build and deploy a web application that turns an arbitrary public website URL
into a downloadable 20–30 second launch film.

The application must provide:

- `video.mp4`: 1920x1080, 20–30 seconds, H.264 video with AAC audio
- `poster.png`: 1920x1080
- `caption.txt`: a short social post

The primary acceptance path is:

1. Open the deployed application in a browser.
2. Enter a public website URL.
3. Start generation and see meaningful progress.
4. Preview the finished video and poster.
5. Download all three files.
6. Finish in less than ten minutes without local intervention.

## 2. Product Strategy

The film should feel derived from the submitted site rather than like a generic
template with a swapped name. The system therefore prioritizes four kinds of
site evidence:

1. Actual screenshots of the submitted page.
2. Exact headings, product copy, CTAs, and metadata from the page.
3. Brand color and typography signals derived from computed styles.
4. A music choice based on the site's apparent tone.

The default path is deterministic and does not require an external model API.
This keeps the deployed application reliable, inexpensive, and testable with
no additional credentials. A simple extraction pipeline selects real page copy
and composes a five-scene story:

1. Opening promise.
2. Product reveal with the hero screenshot.
3. First product benefit with a relevant page screenshot.
4. Second product benefit with a relevant page screenshot.
5. Closing call to action.

The video uses 24 seconds at 24 frames per second. This comfortably matches the
provided 24-second music loops and keeps frame rendering well below the
ten-minute limit.

## 3. Non-Goals

- No user accounts, billing, team workspaces, or video editor.
- No AI-generated imagery or synthetic product UI.
- No speech synthesis or voice-over.
- No distributed queue or Redis dependency.
- No existing website-to-video project, template, prompt pack, plugin, MCP
  server, or hosted launch-video service.

## 4. Architecture

### 4.1 Runtime

One deployable container serves both the compiled frontend and the Python API.

```text
Vue 3 + Vite
     |
     | REST + polling
     v
FastAPI
  |-- site capture (Playwright + Chromium)
  |-- story planner (rule-based, deterministic)
  |-- frame renderer (Playwright + deterministic DOM scenes)
  |-- encoding and verification (FFmpeg + ffprobe)
  |-- persistent job files (local disk / mounted volume)
```

A single in-process worker processes jobs serially. This bounds memory use and
avoids the complexity of an external queue. Job state and outputs live in a
configurable persistent directory so completed files remain downloadable
after a process restart.

### 4.2 Repository layout

```text
backend/
  app/
    api/             FastAPI routes
    core/            settings and validation
    services/        capture, planning, rendering, verification
    storage/         job persistence
    templates/       deterministic video scene document
    main.py
  tests/
  pyproject.toml
frontend/
  src/
    components/
    services/
    App.vue
    main.js
    style.css
  package.json
  vite.config.js
docs/
  DEVELOPMENT.md
Dockerfile
assets/music/
```

Backend and frontend work is committed separately.

## 5. Backend Design

### 5.1 API

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/health` | Container and dependency health |
| `POST` | `/api/jobs` | Validate URL, create a queued job |
| `GET` | `/api/jobs` | Return recent jobs |
| `GET` | `/api/jobs/{id}` | Return status, stage, progress, error, outputs |
| `GET` | `/api/jobs/{id}/files/video.mp4` | Stream or download video |
| `GET` | `/api/jobs/{id}/files/poster.png` | Stream or download poster |
| `GET` | `/api/jobs/{id}/files/caption.txt` | Stream or download caption |

`POST /api/jobs` returns immediately with a job record. Generation runs in the
background worker. The frontend polls the job endpoint until it reaches
`succeeded` or `failed`.

Job stages and approximate progress:

| Stage | Progress |
| --- | --- |
| queued | 0 |
| capturing | 10 |
| planning | 28 |
| rendering | 42 |
| encoding | 82 |
| verifying | 93 |
| succeeded | 100 |

### 5.2 URL safety

- Accept only `http` and `https`.
- Reject URLs containing credentials.
- Resolve hostnames and reject loopback, private, link-local, multicast,
  reserved, and unspecified IP addresses.
- Apply the same validation to main-frame navigation redirects.
- Restrict responses to generated files inside a job directory.

An explicit development-only setting, `ALLOW_PRIVATE_URLS=true`, is required
to test against a local fixture. It is never enabled in the deployed runtime.

### 5.3 Site capture

The capture service uses Playwright:

1. Open the site at a 1600x1000 desktop viewport.
2. Wait for DOM content, best-effort network idle, and fonts.
3. Hide common cookie/consent overlays with a narrow selector list.
4. Scroll once to trigger lazy content and return to the top.
5. Capture a hero screenshot.
6. Locate up to two content sections below the hero and capture viewport
   screenshots scrolled to those headings.
7. Extract:
   - title, meta description, Open Graph fields
   - visible H1/H2/H3 copy
   - heading-plus-supporting-text feature pairs
   - visible button and link CTA text
   - frequent computed colors and fonts
8. Save a normalized `capture.json`.

If section screenshots are unavailable, capture later viewport slices of the
same page. A capture failure produces a clear, retryable job error.

### 5.4 Story planning

`plan.json` has a stable schema:

```json
{
  "version": 1,
  "language": "en",
  "product": {
    "name": "",
    "tagline": "",
    "description": "",
    "url": "",
    "domain": ""
  },
  "cta": {
    "label": "",
    "url": ""
  },
  "theme": {
    "background": "#f4f2ec",
    "surface": "#ffffff",
    "ink": "#171717",
    "accent": "#e6502f",
    "accent_ink": "#ffffff",
    "font_family": "sans-serif"
  },
  "music": "upbeat-120bpm.wav",
  "duration": 24.0,
  "fps": 24,
  "scenes": []
}
```

Planning rules:

- Preserve the website's primary language.
- Prefer page headings and descriptions over invented copy.
- Never invent customers, metrics, awards, integrations, or claims.
- Keep opening text short enough for large display type.
- Map each benefit scene to the closest captured page screenshot.
- Choose from the three supplied music tracks using tone keywords.
- Produce a three-file plan that is valid even for sparse pages.

The caption uses the product name, tagline, description, CTA, and domain. It
contains two or three short sentences and no Markdown.

### 5.5 Theme derivation

The capture service collects frequent computed CSS colors and likely button
backgrounds. Python converts values to RGB, scores saturation and frequency,
and selects:

- a light or dark page background based on luminance
- readable primary text
- a distinctive high-saturation accent with fallback color
- a complementary surface
- contrast-safe text for accent areas

Invalid, transparent, or low-contrast values fall back to a curated palette.

### 5.6 Deterministic scene rendering

The video is a 1920x1080 HTML document with five explicit scenes. Every visual
property is a pure function of time through:

```javascript
window.renderAt(timeInSeconds);
```

The renderer:

1. Embeds plan data, captured images, and the scene document in one page.
2. Opens the page at a 1920x1080 viewport.
3. For each of 576 frames, calls `renderAt(frame / 24)` and writes a
   high-quality JPEG.
4. Renders a PNG poster from a representative product-hero frame.

Visual system:

- bold editorial typography with automatic fit checks
- alternating light, dark, accent, and paper scenes for rhythm
- real website screenshots inside a restrained browser frame
- slow screenshot push-in and parallax
- staggered text reveals, rule wipes, and directional scene wipes
- product name, scene index, and progress line for coherence
- contrast-safe text and bounded text lengths

All animation is frame-driven, so screenshots do not depend on real-time CSS
animation timing.

### 5.7 Encoding and verification

FFmpeg combines the JPEG sequence with the selected loop:

```text
- 1920x1080, 24 fps
- H.264, yuv420p, CRF 19
- AAC 192 kbps
- audio fade in/out, 24-second duration
- +faststart
```

`ffprobe` verifies:

- video width and height
- H.264 codec
- duration between 20 and 30 seconds
- presence of an audio stream

The PNG header verifies poster dimensions. Invalid outputs fail the job and
are never presented as successful.

## 6. Frontend Design

The Vue 3 + Vite interface is a single focused studio page.

### 6.1 States

- **Idle**: product explanation, URL input, example tips.
- **Submitting**: disabled input and immediate feedback.
- **Generating**: stage timeline, animated progress, elapsed time, active URL.
- **Success**: video preview, poster preview, caption editor/readout, and three
  explicit download controls.
- **Failure**: readable error, failed URL, retry action, and preserved input.

### 6.2 Visual direction

- warm paper background, near-black typography, vermilion accent
- strong editorial headline and precise monospaced micro-labels
- asymmetric desktop composition with a framed "screening room" result area
- clear mobile stacking and touch-friendly controls
- no generic dashboard sidebar or card-heavy admin template

Frontend API calls use relative `/api` paths. Vite proxies them to FastAPI in
development, while the production backend serves the built assets.

## 7. Deployment

Target: one Docker container on remote infrastructure with:

- a public HTTPS URL
- at least 1 GB RAM (2 GB preferred)
- a persistent disk mounted at `/data`
- `JOBS_DIR=/data/jobs`
- no `ALLOW_PRIVATE_URLS`
- port supplied through `PORT`

The image installs:

- Python and backend dependencies
- Node only during the frontend build stage
- Playwright Chromium and OS libraries
- FFmpeg/ffprobe
- Latin and CJK fonts

Fly.io is the preferred provider because one Machine plus one volume matches
the architecture. Render or Railway Docker services with a persistent disk
are equivalent fallbacks.

The application adds a tiny presentation-only `/health` response and remains
available after submission. No secrets are required in the default
deterministic mode.

## 8. Verification Plan

### 8.1 Unit tests

- URL and redirect safety
- color parsing, luminance, contrast, and palette fallback
- product name, tagline, benefits, and CTA extraction
- 24-second scene timing invariant
- caption generation and length
- output verification error cases

### 8.2 Integration tests

Run the complete pipeline against a purpose-built local "Northstar Analytics"
fixture page with known product copy, colors, and sections. Confirm:

- all job stages progress to success
- all three files exist
- video is 1920x1080, 24 seconds, H.264, with AAC audio
- poster is 1920x1080
- caption contains fixture-specific text

This local fixture requires the explicit development URL override.

### 8.3 Browser acceptance

Use Chrome to drive the compiled application:

1. Submit the fixture URL.
2. Observe queued/capturing/rendering states.
3. Wait for success.
4. Verify video element metadata and loadability.
5. Verify poster natural size.
6. Verify caption text.
7. Click/fetch each download and check successful responses.

### 8.4 Public-site test

Without the private-URL override, generate a film for at least one public
product website and inspect:

- extracted copy matches the site
- screenshots are relevant and readable
- colors feel associated with the site
- visual frames at 0, 4, 8, 12, 16, 20, and 23 seconds have no blank frames,
  clipping, overlap, or unreadable text
- audio is present, continuous, and fades cleanly
- total generation time is under ten minutes

### 8.5 Deployment acceptance

Repeat the browser workflow on the public deployed URL from a fresh browser
context. Stop local services first. Confirm the compiled frontend, API,
generation, preview, and file downloads all work remotely.

## 9. Git and Documentation

Commit sequence:

1. `docs: define launch film studio development plan`
2. `feat(backend): implement website capture and video pipeline`
3. `test(backend): add pipeline and output verification tests`
4. `feat(frontend): build Vue launch film studio`
5. `chore: add container deployment`
6. `docs: record decisions, validation, and known limitations`

`NOTES.md` records:

- key decisions and why
- limits and failure behavior
- actual outputs inspected
- changes made after inspection
- total time spent

AI collaboration logs are exported separately before submission.

## 10. Acceptance Checklist

- [x] Frontend uses Vue 3 and Vite.
- [x] Backend uses Python and serves the compiled frontend.
- [x] Backend and frontend changes have separate Git commits.
- [x] Public URL validation blocks internal addresses.
- [x] Real page content, screenshots, and colors drive the film.
- [x] Five scenes produce exactly 24 seconds.
- [x] `video.mp4` is 1920x1080, H.264, with audio.
- [x] `poster.png` is 1920x1080.
- [x] `caption.txt` is short, plain text, and site-specific.
- [x] Browser preview and all three downloads work.
- [x] Unit, integration, browser, and public-site checks pass.
- [x] The workflow runs independently on the deployed URL.
- [x] `NOTES.md` and Git history are complete.

## 11. Final Implementation Outcome

The delivered system follows this plan with two deployment-driven changes:

- Railway replaced Fly.io as the live host after Fly.io placed the account
  behind a manual high-risk review. The repository retains `fly.toml` as a
  portable fallback and adds `railway.json` for the active deployment.
- The Railway workspace is capped at 1GB memory. Chromium rendering is
  therefore split into 120-frame browser lifetimes inside an isolated process
  group, and FFmpeg runs after that process group has been reaped. Peak
  observed memory is 515.6MB.

The live application is available at
<https://launch-film-studio-production.up.railway.app>. Detailed evidence from
unit tests, fixture renders, browser acceptance, a public-site render, and the
final deployed acceptance is recorded in `NOTES.md`.
