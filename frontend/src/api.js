/**
 * Thin API client for the DealFlow Scout FastAPI backend.
 * In dev, Vite proxies /api to localhost:8000.
 */

const BASE = "";  // same origin; Vite proxies in dev
const REQUEST_TIMEOUT_MS = 15_000;

function buildApiError(res, body) {
  const detail = body?.detail || `API error ${res.status}`;
  const requestId = body?.request_id || res.headers.get("X-Request-ID") || null;
  const message = requestId ? `${detail} (request id: ${requestId})` : detail;
  const err = new Error(message);
  err.requestId = requestId;
  err.status = res.status;
  err.detail = detail;
  return err;
}

async function request(path, options = {}) {
  const {
    timeoutMs = REQUEST_TIMEOUT_MS,
    signal: externalSignal,
    ...fetchOptions
  } = options;

  const controller = new AbortController();
  const timeoutId = setTimeout(() => {
    controller.abort();
  }, timeoutMs);
  const onExternalAbort = () => controller.abort();

  if (externalSignal) {
    if (externalSignal.aborted) {
      controller.abort();
    } else {
      externalSignal.addEventListener("abort", onExternalAbort, { once: true });
    }
  }

  let res;
  try {
    res = await fetch(`${BASE}${path}`, {
      headers: { "Content-Type": "application/json", ...fetchOptions.headers },
      ...fetchOptions,
      signal: controller.signal,
    });
  } catch (error) {
    if (error?.name === "AbortError") {
      if (externalSignal?.aborted) {
        throw new Error("Request was cancelled");
      }
      throw new Error(`Request timed out after ${timeoutMs}ms`);
    }
    throw error;
  } finally {
    clearTimeout(timeoutId);
    if (externalSignal) {
      externalSignal.removeEventListener("abort", onExternalAbort);
    }
  }

  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw buildApiError(res, body);
  }
  return res.json();
}

export const api = {
  // Dashboard
  getStats: () => request("/api/stats"),
  getStatus: () => request("/api/status"),
  getLogs: (lines = 150) => request(`/api/logs?lines=${lines}`),

  // Companies
  getCompanies: (params = {}) => {
    const qs = new URLSearchParams();
    for (const [k, v] of Object.entries(params)) {
      if (v !== undefined && v !== null && v !== "") qs.set(k, v);
    }
    return request(`/api/companies?${qs}`);
  },
  patchCompany: (scrapedId, payload) =>
    request(`/api/companies/${encodeURIComponent(scrapedId)}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  bulkUpdateCompanies: (payload) =>
    request("/api/companies/bulk-update", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  // Enrichment (Hunter)
  enrichSingle: (scrapedId) =>
    request("/api/enrichment/hunter", {
      method: "POST",
      body: JSON.stringify({ scraped_id: scrapedId }),
      timeoutMs: 30_000,
    }),
  enrichBulk: (scrapedIds) =>
    request("/api/enrichment/hunter/bulk", {
      method: "POST",
      body: JSON.stringify({ scraped_ids: scrapedIds }),
      timeoutMs: 120_000,
    }),

  // Runs
  triggerRun: (source = "daily", dryRun = false) =>
    request("/api/run", {
      method: "POST",
      body: JSON.stringify({ source, dry_run: dryRun }),
    }),
  getRunStatus: () => request("/api/run/status"),

  // Health
  health: () => request("/api/health"),
};
