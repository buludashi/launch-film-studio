# Notes

## Submission

- Deployed application:
  <https://launch-film-studio-production.up.railway.app>
- Source and commit history:
  <https://github.com/buludashi/launch-film-studio>
- No login is required. The interface is in Simplified Chinese: open the
  deployed URL, enter a public website URL, and select **生成发布片**.
- The deployed workflow, generated artifacts, and recent-job history remain
  available independently of the development computer.

## What I built

Launch Film Studio is a Vue 3 + Vite frontend backed by a Python FastAPI
service. A job captures the submitted page with Playwright, extracts real page
copy and visual signals, creates a five-scene editorial plan, renders 576
frame-driven HTML scenes, and encodes a 24-second 1080p film with FFmpeg.
Every successful job produces `video.mp4`, `poster.png`, and `caption.txt`.

The interface shows a meaningful stage timeline while the serial worker runs.
Finished jobs show the playable film, poster, caption, and three explicit
download actions. Recent jobs can be reopened after a page refresh.

## Key decisions

### Real site evidence over a generic template

The film uses:

- viewport screenshots from the actual submitted page, including two
  editorially selected content sections
- the site's real H1/H2/H3 copy, descriptions, and primary CTA
- a palette derived from computed background, text, button, link, and
  theme-color values
- one of the three supplied music loops, selected from the page's content tone

Benefit sections are ranked to favor product capabilities and de-emphasize
customer-story, demo, podcast, and question headings when stronger product
evidence exists. The selected benefit heading is then matched back to its
captured screenshot.

### Deterministic planning instead of a model dependency

The default planner does not require an API key or external model call. It
selects exact site copy with explicit checks and bounded lengths. This makes
the deployed application work for every review URL without secret setup or
per-run model cost, and avoids inventing metrics, customers, or product
claims. The trade-off is that editorial judgment is rule-based rather than
open-ended semantic reasoning; sparse or unusually structured pages receive a
simpler but still valid story.

### A 24-second, five-scene structure

The fixed timeline is:

1. 4.5s opening promise
2. 5.5s product reveal
3. 5.0s first benefit
4. 5.0s second benefit
5. 4.0s CTA and brand close

This matches the supplied ~24-second music loops, stays comfortably inside
the required 20–30 second range, and keeps one request well below the
ten-minute limit. There is no voice-over; concise on-screen text plus an
original motion system and music communicates the launch.

### Renderer isolation and bounded memory

Rendering is deterministic: every CSS/DOM property is computed from the
frame time through `window.renderAt(t)`. Chromium renders 120 frames per
browser lifetime, then restarts to bound memory. A separate process group
performs browser rendering and is reaped before FFmpeg starts, preventing
orphaned Chromium processes from competing with the encoder.

FFmpeg uses `veryfast` x264, two threads, one filter thread, CRF 20, AAC
192 kbps, and `+faststart`. Transient JPEG frames are deleted after encoding,
including on failure.

### One container and one serial worker

A single Railway container serves the compiled Vue assets and the API. A
single in-process worker handles one job at a time, bounding CPU/memory use
without Redis or a separate queue service. Job metadata and generated files
are stored on a mounted Railway volume at `/data/jobs`, so completed films and
their downloads survive restarts and redeployments.

Only public `http`/`https` URLs are accepted. Loopback, private, link-local,
reserved, and unspecified IP targets are rejected, including resources and
main-frame redirects loaded by the capture browser.

## Limitations and failure behavior

- The product is a launch-film generator, not a video editor. Users cannot
  manually reorder scenes or replace individual clips.
- Capture uses the submitted landing page only; it does not crawl an entire
  multi-page site.
- Login-protected, paywalled, bot-blocked, or entirely canvas-rendered sites
  may fail capture or expose little readable copy. Failures are shown in the
  UI with the URL preserved and a retry action.
- Planning is deterministic and does not use an LLM. It will not infer a
  sophisticated campaign narrative when the page itself contains little
  useful product copy.
- Video typography uses bundled/system Latin and CJK fonts rather than
  downloading each site's proprietary font.
- Music is one of the supplied instrumental loops; there is no generated
  soundtrack or voice-over.
- A server restart interrupts an active render. The job is marked failed on
  startup and can be retried; previously completed outputs remain available.
- Railway's current workspace quota caps the service at 1GB memory. The final
  isolated renderer stays well below that cap, but rendering is serial by
  design.

## Verification performed

### Automated and build checks

- Backend unit/API suite: **17 passed** with `pytest -q`.
- Python compilation: passed for `app` and `scripts`.
- Scene JavaScript syntax: passed with `node --check`.
- Frontend production build: passed with Vite 5.4.21; fonts are bundled and no
  runtime font request is required.

The suite covers URL safety, color parsing/contrast, palette derivation,
site-specific planning, caption composition, sparse-page fallback, API
validation, and exact timing invariants.

### Local complete pipeline

The purpose-built Northstar Analytics fixture produced:

- elapsed time: **29.73s**
- video: 1920x1080, 24.000s, H.264, `yuv420p`, AAC, 3.57MB
- poster: 1920x1080 PNG
- caption: 167 characters
- `blackdetect`: no black frames detected
- `silencedetect` at -55dB/0.8s: no silent gaps detected
- audio levels: mean -14.4dB, peak -0.6dB
- automatic scene layout audit: no clipped text or elements outside the frame

### Local browser acceptance

Chrome drove the compiled app from URL submission through completion. The
test passed all 11 checks: health, title, bundled font, desktop overflow,
video metadata, poster dimensions, site-specific caption, three attachment
downloads, mobile overflow, console errors, and failed network responses.

### Public-site checks

Two real-world checks used `https://basecamp.com/` with production URL safety
enabled:

- local full generation completed in **30.53s**
- the ranked benefit scenes were **Durable infrastructure** and **Dependable
  customer service**, each matched to its captured page section
- opening/product/benefit/close scenes used real Basecamp copy and screenshots
- the output passed timing, codec, audio, black-frame, and silence checks

### Baidu homepage compatibility check

The real `https://www.baidu.com/` homepage was also tested because it is a
sparse, interactive search homepage with no visible semantic H1/H2/H3
headings. After the capture fallback described below, both local and deployed
generation completed successfully:

- local generation: 28.95s
- final deployed generation: **70.67s**
- video: 1920x1080, 24s, H.264/yuv420p with AAC audio
- caption: site-specific Chinese copy using Baidu's real meta description
- poster and all three downloads: HTTP 200
- browser console errors and bad responses: 0
- no black frames or silent gaps detected

### Taobao heavy-homepage compatibility check

The real `https://www.taobao.com/` homepage initially crashed Chromium on the
1GB Railway container during capture. The final capture pipeline runs each
attempt in its own process group, reaps all browser memory before retrying,
and degrades through three modes:

1. normal: media and manifests blocked, Service Workers blocked
2. lightweight: also blocks fonts, shortens load waiting and scrolling
3. minimal: also blocks images and runs the page without page JavaScript,
   preserving static HTML/CSS, title, meta description, and a reliable hero
   screenshot

The deployed Taobao job completed in about **83 seconds**. A browser follow-up
reopened the generated film and confirmed:

- product name: 淘宝
- video: 1920x1080, 24s, H.264/yuv420p with AAC audio
- poster: 1920x1080 and visibly loaded from the online endpoint
- video, poster, and caption download endpoints all returned HTTP 200
- caption and on-screen brand copy use Taobao's real Chinese description
- console errors and bad responses: 0

### Final deployed acceptance

The final Chinese-interface Railway deployment was tested from a fresh Chrome
context after deploying commit `241921c`:

- URL: <https://launch-film-studio-production.up.railway.app>
- input site: <https://basecamp.com/>
- remote end-to-end time from browser submission to usable preview/downloads:
  **73.40s**, well under ten minutes
- video metadata read by Chrome: 1920x1080, 24s
- poster natural size: 1920x1080
- caption and all three download responses: HTTP 200 with attachment headers
- result heading displayed in Chinese: **按下播放。然后发布。**
- browser console errors: 0
- bad HTTP responses: 0
- deployed `video.mp4` was independently checked with `ffprobe`: H.264,
  `yuv420p`, 1920x1080, AAC audio, 24.000s; the localized run produced
  5,235,426 bytes
- deployed video `blackdetect` and `silencedetect`: no detected issues
- Railway metrics during the successful render: maximum memory **515.6MB** of
  the 1,024MB quota; maximum CPU 1.51 of 2 vCPU; idle memory about 72MB

## Changes made after checking actual outputs

1. **Brand accent correction.** Initial color scoring used HSL saturation,
   which incorrectly treated a near-white button as highly saturated and
   selected gray instead of the site's vermilion. Scoring was changed to
   normalized chroma and verified against both light and dark themes.
2. **Transition correction.** `blackdetect` found a short dark gap at the
   first dark-scene transition because wipe progress was normalized by local
   time. The wipe now uses a fixed 0.68s window; the regenerated film has no
   detected black frames.
3. **Editorial-to-screenshot matching.** Basecamp initially chose customer
   story headings and reused a screenshot for two different benefits. Benefit
   ranking, near-bottom section capture, same-viewport capture, and unique
   asset assignment were added. Final output matches both chosen headings.
4. **Remote memory limit.** The first Railway render reached roughly 813MB in
   Chromium and FFmpeg was terminated at the workspace's 1GB cap. Rendering
   was moved to isolated process groups with 120-frame browser chunks, and
   FFmpeg was switched to a lower-memory configuration. Peak memory fell to
   roughly 516MB and the full deployed workflow succeeded.
5. **Railway volume permissions.** Railway mounts volumes as root; the
   container now runs in the platform container context with write access to
   `/data/jobs`.
6. **Chinese product interface.** The entire studio UI, stage timeline,
   validation, retry, result, and recent-job states were localized to
   Simplified Chinese. Site-derived video content and captions continue to
   follow the submitted website's language.
7. **Heading-free homepage support.** Baidu's homepage exposes no visible
   semantic headings, causing an `IndexError` during hero screenshot metadata
   creation. The capture fallback now uses the document title when no heading
   exists, the sparse-page planner uses clean meta-description sentences
   instead of navigation text, and Chinese fallback scene labels are used.
8. **Heavy homepage capture.** Taobao's JavaScript and media volume crashed
   Chromium under the 1GB limit. Capture attempts now run in isolated process
   groups, browser resources are progressively blocked, the minimal fallback
   disables page scripts and unnecessary media, and generic `alt="logo"`
   values or campaign-only page titles are no longer accepted as the product
   name.

## Time

Active assistant implementation and verification time was approximately
**95 minutes**, from the first development-plan commit at 17:00 to the
successful deployed Taobao compatibility verification around 18:35 China Standard Time. This
excludes time spent by the candidate completing external account
authentication and verification.

## AI collaboration record

This project was built in the Codex desktop session associated with this
repository. The native Codex session export containing the complete prompts,
responses, commands, edits, tests, and deployment actions must be exported
from the Codex app and uploaded with the submission. A summary is not a
substitute for that native session export.
