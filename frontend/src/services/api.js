async function request(path, options = {}) {
  let response;
  try {
    response = await fetch(path, {
      ...options,
      headers: {
        "Content-Type": "application/json",
        ...(options.headers || {}),
      },
    });
  } catch {
    throw new Error(
      "无法连接发布片工作室，请检查网络后重试。",
    );
  }

  let payload = null;
  const contentType = response.headers.get("content-type") || "";
  if (contentType.includes("application/json")) {
    payload = await response.json();
  } else {
    payload = await response.text();
  }

  if (!response.ok) {
    const detail =
      payload && typeof payload === "object" ? payload.detail : payload;
    throw new Error(detail || `请求失败（状态码 ${response.status}）。`);
  }
  return payload;
}

export function getHealth() {
  return request("/health");
}

export function getJobs(limit = 5) {
  return request(`/api/jobs?limit=${limit}`);
}

export function getJob(jobId) {
  return request(`/api/jobs/${encodeURIComponent(jobId)}`);
}

export function createJob(url) {
  return request("/api/jobs", {
    method: "POST",
    body: JSON.stringify({ url }),
  });
}
