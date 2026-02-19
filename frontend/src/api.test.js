/**
 * Unit tests for the API client module.
 *
 * Uses Vitest's built-in mock capabilities to stub global fetch.
 */
import { describe, it, expect, vi, beforeEach } from "vitest";

// Stub fetch before importing api module
const mockFetch = vi.fn();
vi.stubGlobal("fetch", mockFetch);

const { api } = await import("./api.js");

function jsonResponse(body, status = 200) {
  return Promise.resolve({
    ok: status >= 200 && status < 300,
    status,
    headers: new Headers({ "X-Request-ID": "test-rid" }),
    json: () => Promise.resolve(body),
  });
}

beforeEach(() => {
  mockFetch.mockReset();
});

describe("api.health", () => {
  it("calls /api/health and returns parsed JSON", async () => {
    mockFetch.mockReturnValue(jsonResponse({ status: "ok" }));
    const result = await api.health();
    expect(result).toEqual({ status: "ok" });
    expect(mockFetch).toHaveBeenCalledOnce();
    const [url] = mockFetch.mock.calls[0];
    expect(url).toBe("/api/health");
  });
});

describe("api.getStats", () => {
  it("calls /api/stats", async () => {
    mockFetch.mockReturnValue(jsonResponse({ total: 5 }));
    const result = await api.getStats();
    expect(result.total).toBe(5);
  });
});

describe("api.getCompanies", () => {
  it("passes query params", async () => {
    mockFetch.mockReturnValue(jsonResponse({ companies: [] }));
    await api.getCompanies({ source: "YC", status: "New" });
    const [url] = mockFetch.mock.calls[0];
    expect(url).toContain("source=YC");
    expect(url).toContain("status=New");
  });

  it("omits empty params", async () => {
    mockFetch.mockReturnValue(jsonResponse({ companies: [] }));
    await api.getCompanies({ source: "YC", status: "" });
    const [url] = mockFetch.mock.calls[0];
    expect(url).toContain("source=YC");
    expect(url).not.toContain("status=");
  });
});

describe("api.patchCompany", () => {
  it("sends PATCH with JSON body", async () => {
    mockFetch.mockReturnValue(jsonResponse({ company: {} }));
    await api.patchCompany("yc_1", { status: "Approved" });
    const [url, opts] = mockFetch.mock.calls[0];
    expect(url).toBe("/api/companies/yc_1");
    expect(opts.method).toBe("PATCH");
    expect(JSON.parse(opts.body)).toEqual({ status: "Approved" });
  });
});

describe("api.enrichSingle", () => {
  it("posts scraped_id", async () => {
    mockFetch.mockReturnValue(jsonResponse({ result: { outcome: "enriched" } }));
    await api.enrichSingle("yc_1");
    const [url, opts] = mockFetch.mock.calls[0];
    expect(url).toBe("/api/enrichment/hunter");
    expect(JSON.parse(opts.body)).toEqual({ scraped_id: "yc_1" });
  });
});

describe("api.enrichBulk", () => {
  it("posts array of ids", async () => {
    mockFetch.mockReturnValue(jsonResponse({ enriched_count: 2 }));
    await api.enrichBulk(["a", "b"]);
    const [, opts] = mockFetch.mock.calls[0];
    expect(JSON.parse(opts.body)).toEqual({ scraped_ids: ["a", "b"] });
  });
});

describe("api.triggerRun", () => {
  it("posts run config", async () => {
    mockFetch.mockReturnValue(jsonResponse({ status: "started" }));
    await api.triggerRun("daily", true);
    const [, opts] = mockFetch.mock.calls[0];
    expect(JSON.parse(opts.body)).toEqual({ source: "daily", dry_run: true });
  });
});

describe("error handling", () => {
  it("throws with detail and request_id on non-ok response", async () => {
    mockFetch.mockReturnValue(
      jsonResponse({ detail: "Unauthorized", request_id: "rid-1" }, 401)
    );
    await expect(api.health()).rejects.toThrow("Unauthorized");
  });

  it("throws timeout error on abort", async () => {
    mockFetch.mockImplementation(() => {
      const err = new Error("aborted");
      err.name = "AbortError";
      return Promise.reject(err);
    });
    await expect(api.health()).rejects.toThrow(/timed out|cancelled/i);
  });
});
