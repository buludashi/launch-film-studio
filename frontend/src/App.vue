<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from "vue";
import { createJob, getHealth, getJob, getJobs } from "./services/api";

const STORAGE_KEY = "launch-film-studio:last-job";

const url = ref("");
const job = ref(null);
const health = ref(null);
const recentJobs = ref([]);
const submitting = ref(false);
const formError = ref("");
const copied = ref(false);
const now = ref(Date.now());

let pollTimer = null;
let clockTimer = null;

const active = computed(() =>
  ["queued", "running"].includes(job.value?.status),
);
const succeeded = computed(() => job.value?.status === "succeeded");
const failed = computed(() => job.value?.status === "failed");
const displayDomain = computed(() => {
  if (!job.value?.url) return "";
  try {
    return new URL(job.value.url).hostname.replace(/^www\./, "");
  } catch {
    return job.value.url;
  }
});
const elapsedLabel = computed(() => {
  if (!job.value?.created_at) return "0:00";
  const started = new Date(job.value.created_at).getTime();
  const ended =
    job.value.updated_at && !active.value
      ? new Date(job.value.updated_at).getTime()
      : now.value;
  const seconds = Math.max(0, Math.floor((ended - started) / 1000));
  const minutes = Math.floor(seconds / 60);
  return `${minutes}:${String(seconds % 60).padStart(2, "0")}`;
});
const showProtocol = computed(
  () => !/^https?:\/\//i.test(url.value.trim()),
);

const stages = computed(() => {
  const currentProgress = job.value?.progress || 0;
  const failedNow = failed.value;
  return [
    {
      key: "capture",
      label: "Capture",
      description: "Real screenshots, words, and brand signals",
      threshold: 28,
    },
    {
      key: "plan",
      label: "Direct",
      description: "A five-scene story built from the site",
      threshold: 42,
    },
    {
      key: "render",
      label: "Render",
      description: "576 frames in 1080p with original motion",
      threshold: 93,
    },
    {
      key: "verify",
      label: "Master",
      description: "H.264 video, AAC music, poster, and caption",
      threshold: 100,
    },
  ].map((stage, index) => {
    const previousThreshold = index === 0 ? 0 : [28, 42, 93, 100][index - 1];
    let state = "waiting";
    if (currentProgress >= stage.threshold) state = "complete";
    else if (
      active.value &&
      currentProgress >= previousThreshold &&
      (currentProgress < stage.threshold || index === 0)
    ) {
      state = "active";
    }
    if (failedNow && state === "active") state = "failed";
    return { ...stage, state };
  });
});

const output = computed(() => {
  if (!job.value || !succeeded.value) return null;
  const base = `/api/jobs/${job.value.id}/files`;
  return {
    video: `${base}/video.mp4`,
    poster: `${base}/poster.png`,
    caption: `${base}/caption.txt`,
    videoDownload: `${base}/video.mp4?download=true`,
    posterDownload: `${base}/poster.png?download=true`,
    captionDownload: `${base}/caption.txt?download=true`,
  };
});

const verification = computed(
  () => job.value?.result?.verification || null,
);
const durationLabel = computed(() => {
  const duration = verification.value?.video?.duration_seconds;
  return duration ? `${Number(duration).toFixed(1)}s` : "24.0s";
});

function stopPolling() {
  if (pollTimer) {
    clearTimeout(pollTimer);
    pollTimer = null;
  }
}

async function refreshRecent() {
  try {
    recentJobs.value = await getJobs(5);
  } catch {
    // Recent history is supportive UI; the primary flow should still work.
  }
}

async function pollJob(jobId) {
  stopPolling();
  try {
    const current = await getJob(jobId);
    if (job.value?.id !== jobId) return;
    job.value = current;
    if (["queued", "running"].includes(current.status)) {
      pollTimer = setTimeout(() => pollJob(jobId), 1000);
    } else {
      localStorage.removeItem(STORAGE_KEY);
      await refreshRecent();
    }
  } catch (error) {
    if (job.value?.id !== jobId) return;
    job.value = {
      ...job.value,
      status: "failed",
      stage: "failed",
      message: "Connection to the job was lost",
      error: error.message,
    };
    await refreshRecent();
  }
}

async function submitJob(rawUrl = url.value) {
  const candidate = String(rawUrl || "").trim();
  if (!candidate) {
    formError.value = "Enter a public website URL to begin.";
    return;
  }
  formError.value = "";
  submitting.value = true;
  copied.value = false;
  try {
    const created = await createJob(candidate);
    job.value = created;
    url.value = candidate;
    localStorage.setItem(STORAGE_KEY, created.id);
    await refreshRecent();
    await pollJob(created.id);
  } catch (error) {
    formError.value = error.message;
  } finally {
    submitting.value = false;
  }
}

function openJob(entry) {
  if (active.value) return;
  job.value = entry;
  url.value = entry.url;
  copied.value = false;
  if (["queued", "running"].includes(entry.status)) {
    localStorage.setItem(STORAGE_KEY, entry.id);
    pollJob(entry.id);
  }
  window.scrollTo({ top: 0, behavior: "smooth" });
}

function startFresh() {
  if (active.value) return;
  stopPolling();
  job.value = null;
  formError.value = "";
  url.value = "";
  copied.value = false;
  localStorage.removeItem(STORAGE_KEY);
  window.scrollTo({ top: 0, behavior: "smooth" });
}

async function copyCaption() {
  const text = job.value?.outputs?.caption
    ? await fetch(job.value.outputs.caption).then((response) => response.text())
    : "";
  if (!text) return;
  try {
    await navigator.clipboard.writeText(text);
    copied.value = true;
    setTimeout(() => {
      copied.value = false;
    }, 1800);
  } catch {
    copied.value = false;
  }
}

function formatRecentDate(value) {
  try {
    return new Intl.DateTimeFormat("en", {
      month: "short",
      day: "numeric",
      hour: "numeric",
      minute: "2-digit",
    }).format(new Date(value));
  } catch {
    return "";
  }
}

function statusLabel(entry) {
  if (entry.status === "succeeded") return "Ready";
  if (entry.status === "failed") return "Failed";
  return `${entry.progress || 0}%`;
}

onMounted(async () => {
  clockTimer = setInterval(() => {
    now.value = Date.now();
  }, 1000);
  try {
    health.value = await getHealth();
  } catch {
    health.value = null;
  }
  await refreshRecent();

  const stored = localStorage.getItem(STORAGE_KEY);
  if (stored) {
    try {
      const restored = await getJob(stored);
      job.value = restored;
      url.value = restored.url;
      if (["queued", "running"].includes(restored.status)) pollJob(stored.id);
    } catch {
      localStorage.removeItem(STORAGE_KEY);
    }
  }
});

onBeforeUnmount(() => {
  stopPolling();
  if (clockTimer) clearInterval(clockTimer);
});
</script>

<template>
  <div class="site-shell">
    <header class="topbar">
      <button class="brand" type="button" aria-label="Launch Film Studio home" @click="startFresh">
        <span class="brand-glyph" aria-hidden="true"><i></i><b></b></span>
        <span class="brand-word">Launch Film Studio</span>
      </button>
      <div class="topbar-right">
        <span class="format-note">1920 × 1080 / 24 SECONDS</span>
        <span class="system-state" :class="{ offline: health && health.status !== 'ok' }">
          <i></i>
          {{ health?.status === "ok" ? "Studio online" : "Connecting" }}
        </span>
      </div>
    </header>

    <main>
      <section class="hero" :class="{ 'has-job': job }">
        <div class="hero-copy">
          <div class="micro-label"><span>01</span> Website to launch film</div>
          <h1>
            Your website,
            <em>cut into a launch film.</em>
          </h1>
          <p class="hero-lede">
            Enter a public URL. We capture the real product, direct a five-scene
            story, and master a 24-second film with music in minutes.
          </p>

          <form class="url-form" @submit.prevent="submitJob()">
            <label for="site-url">Website URL</label>
            <div class="url-control" :class="{ error: formError }">
              <span v-if="showProtocol" class="protocol" aria-hidden="true">https://</span>
              <input
                id="site-url"
                v-model="url"
                name="url"
                type="text"
                inputmode="url"
                autocomplete="url"
                placeholder="yourproduct.com"
                :disabled="active || submitting"
                aria-describedby="url-hint url-error"
              />
              <button
                class="generate-button"
                type="submit"
                :disabled="active || submitting || !url.trim()"
              >
                <span>{{ active || submitting ? "Generating" : job ? "Cut another" : "Generate film" }}</span>
                <svg viewBox="0 0 24 24" aria-hidden="true">
                  <path d="M5 12h13M13 6l6 6-6 6" />
                </svg>
              </button>
            </div>
            <p v-if="formError" id="url-error" class="form-error" role="alert">
              {{ formError }}
            </p>
            <p v-else id="url-hint" class="form-hint">
              Public marketing sites work best. No login or setup required.
            </p>
          </form>

          <div class="proof-row" aria-label="Output specifications">
            <div><strong>24s</strong><span>Launch story</span></div>
            <div><strong>1080p</strong><span>H.264 + AAC</span></div>
            <div><strong>5</strong><span>Purposeful scenes</span></div>
            <div><strong>3</strong><span>Ready-to-post files</span></div>
          </div>
        </div>

        <aside class="screening-card" aria-label="Film process preview">
          <div class="screening-head">
            <span>SCREENING ROOM</span>
            <span>TAKE {{ job ? "01" : "—" }}</span>
          </div>

          <div v-if="!job" class="idle-slate">
            <div class="slate-frame">
              <span class="slate-number">24</span>
              <div class="slate-lines" aria-hidden="true">
                <i></i><i></i><i></i><i></i>
              </div>
              <div class="slate-caption">SECONDS / 576 FRAMES / ONE TAKE</div>
            </div>
            <div class="slate-footer">
              <span>REAL SITE CAPTURE</span>
              <span>ORIGINAL MOTION</span>
              <span>READY TO POST</span>
            </div>
          </div>

          <div v-else-if="active" class="working-slate">
            <div class="working-meta">
              <div>
                <span class="working-label">NOW GENERATING</span>
                <h2>{{ displayDomain }}</h2>
              </div>
              <span class="elapsed">{{ elapsedLabel }}</span>
            </div>
            <div class="working-progress" aria-hidden="true">
              <i :style="{ width: `${job.progress || 0}%` }"></i>
            </div>
            <div class="working-message">
              <span>{{ job.progress || 0 }}%</span>
              <p>{{ job.message }}</p>
            </div>
            <ol class="stage-list">
              <li v-for="(stage, index) in stages" :key="stage.key" :class="stage.state">
                <div class="stage-marker">
                  <span v-if="stage.state === 'complete'">✓</span>
                  <span v-else>{{ String(index + 1).padStart(2, "0") }}</span>
                </div>
                <div>
                  <strong>{{ stage.label }}</strong>
                  <p>{{ stage.description }}</p>
                </div>
              </li>
            </ol>
          </div>

          <div v-else-if="failed" class="failure-slate" role="alert">
            <div class="failure-mark">!</div>
            <span class="working-label">THE CUT STOPPED</span>
            <h2>We couldn’t finish this film.</h2>
            <p>{{ job.error || "The website could not be turned into a film." }}</p>
            <button class="retry-button" type="button" :disabled="submitting" @click="submitJob(job.url)">
              Try this URL again
              <span aria-hidden="true">↗</span>
            </button>
          </div>

          <div v-else class="success-slate">
            <span class="working-label">FILM READY / TAKE 01</span>
            <h2>{{ job.result?.product_name || displayDomain }}</h2>
            <p>{{ job.result?.tagline }}</p>
            <div class="success-tags">
              <span>{{ durationLabel }}</span>
              <span>1920 × 1080</span>
              <span>H.264 + AAC</span>
            </div>
            <a class="jump-link" href="#screening-result">Open the screening room <span>↓</span></a>
          </div>
        </aside>
      </section>

      <section v-if="succeeded && output" id="screening-result" class="result-section">
        <div class="section-heading">
          <div>
            <div class="micro-label"><span>02</span> Final cut</div>
            <h2>Press play. Then post it.</h2>
          </div>
          <div class="result-actions">
            <a class="download-primary" :href="output.videoDownload">
              Download video.mp4
              <svg viewBox="0 0 24 24" aria-hidden="true">
                <path d="M12 3v12m0 0 5-5m-5 5-5-5M4 20h16" />
              </svg>
            </a>
            <button class="quiet-button" type="button" @click="startFresh">Cut another site</button>
          </div>
        </div>

        <div class="result-grid">
          <article class="video-panel">
            <div class="panel-label">
              <span>VIDEO.MP4</span>
              <span>{{ durationLabel }} / 24 FPS</span>
            </div>
            <div class="video-frame">
              <video
                :src="output.video"
                :poster="output.poster"
                controls
                playsinline
                preload="metadata"
              >
                Your browser does not support HTML video playback.
              </video>
            </div>
            <div class="technical-row">
              <span><i></i> 1920 × 1080</span>
              <span><i></i> H.264 / yuv420p</span>
              <span><i></i> AAC 192 kbps</span>
              <span><i></i> faststart</span>
            </div>
          </article>

          <div class="asset-column">
            <article class="poster-panel">
              <div class="panel-label">
                <span>POSTER.PNG</span>
                <span>1920 × 1080</span>
              </div>
              <a :href="output.posterDownload" class="poster-image-link" aria-label="Download poster.png">
                <img
                  :src="output.poster"
                  :alt="`Poster for ${job.result?.product_name || displayDomain}`"
                />
                <span class="poster-download">PNG <b>↓</b></span>
              </a>
            </article>

            <article class="caption-panel">
              <div class="panel-label">
                <span>CAPTION.TXT</span>
                <button type="button" @click="copyCaption">
                  {{ copied ? "Copied" : "Copy text" }}
                </button>
              </div>
              <blockquote>
                {{ job.result?.caption || "Your site-specific social caption is ready to download." }}
              </blockquote>
              <a :href="output.captionDownload" class="caption-download">
                Download caption.txt
                <span aria-hidden="true">↓</span>
              </a>
            </article>
          </div>
        </div>

        <div class="source-note">
          <span class="source-icon" aria-hidden="true">✦</span>
          <p>
            Built from <strong>{{ displayDomain }}</strong> — real screenshots,
            real page copy, and a palette sampled from the site.
          </p>
          <span>{{ job.result?.music?.replace(".wav", "").replaceAll("-", " ") }}</span>
        </div>
      </section>

      <section v-if="recentJobs.length" class="recent-section" aria-labelledby="recent-heading">
        <div class="recent-heading">
          <h2 id="recent-heading">Recent cuts</h2>
          <span>{{ recentJobs.length }} {{ recentJobs.length === 1 ? "film" : "films" }}</span>
        </div>
        <div class="recent-grid">
          <button
            v-for="(entry, index) in recentJobs"
            :key="entry.id"
            class="recent-card"
            :class="{ selected: job?.id === entry.id }"
            type="button"
            :disabled="active"
            @click="openJob(entry)"
          >
            <span class="recent-index">{{ String(index + 1).padStart(2, "0") }}</span>
            <span class="recent-copy">
              <strong>{{ entry.result?.product_name || entry.url.replace(/^https?:\/\//, "").replace(/\/$/, "") }}</strong>
              <small>{{ formatRecentDate(entry.created_at) }}</small>
            </span>
            <span class="recent-status" :class="entry.status">{{ statusLabel(entry) }}</span>
          </button>
        </div>
      </section>
    </main>

    <footer class="footer">
      <div class="brand footer-brand">
        <span class="brand-glyph" aria-hidden="true"><i></i><b></b></span>
        <span class="brand-word">Launch Film Studio</span>
      </div>
      <p>Point at a URL. Leave with a launch film.</p>
      <span class="footer-format">VUE 3 / PYTHON / 24 FPS</span>
    </footer>
  </div>
</template>
