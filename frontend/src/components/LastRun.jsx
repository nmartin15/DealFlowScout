import React from "react";

function formatDate(iso) {
  if (!iso) return "N/A";
  try {
    const d = new Date(iso);
    return d.toLocaleString();
  } catch {
    return iso;
  }
}

function formatDuration(seconds) {
  if (seconds == null) return "";
  if (seconds < 60) return `${seconds.toFixed(1)}s`;
  return `${(seconds / 60).toFixed(1)} min`;
}

function formatRequestHealth(health = {}) {
  const entries = Object.entries(health).filter(([, value]) => {
    return value && typeof value.total_requests === "number" && value.total_requests > 0;
  });
  if (entries.length === 0) return "N/A";
  return entries
    .map(([source, value]) => {
      const pct = Number(value.failure_rate || 0) * 100;
      return `${source}: ${value.failed_requests}/${value.total_requests} failed (${pct.toFixed(1)}%)`;
    })
    .join(" | ");
}

export default function LastRun({ data, loading }) {
  if (loading && !data) return null;

  if (!data || data.status === "unknown") {
    return (
      <div className="last-run">
        <span className="badge unknown">
          <span className="dot" /> No runs yet
        </span>
        <span className="meta">{data?.message || "Run the pipeline to see status here."}</span>
      </div>
    );
  }

  const statusClass =
    data.status === "success" ? "success" : data.status === "failure" ? "failure" : "unknown";

  return (
    <div className="last-run">
      <span className={`badge ${statusClass}`}>
        <span className="dot" />
        {data.status}
      </span>
      <span className="meta">
        <strong>{formatDate(data.timestamp_utc)}</strong>
      </span>
      <span className="meta">
        Source: <strong>{data.source || "?"}</strong>
      </span>
      {data.duration_seconds != null && (
        <span className="meta">
          Duration: <strong>{formatDuration(data.duration_seconds)}</strong>
        </span>
      )}
      <span className="meta">
        Scraped: <strong>{data.companies_scraped ?? 0}</strong> | Written:{" "}
        <strong>{data.companies_written ?? 0}</strong>
      </span>
      <span className="meta">
        Request Health: <strong>{formatRequestHealth(data.request_health)}</strong>
      </span>
      {data.errors && data.errors.length > 0 && (
        <span className="meta" style={{ color: "var(--red)" }}>
          {data.errors.length} error(s)
        </span>
      )}
    </div>
  );
}
