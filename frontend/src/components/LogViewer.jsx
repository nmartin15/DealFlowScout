import React, { useState, useEffect, useRef } from "react";
import { api } from "../api";

function classifyLine(line) {
  if (/\[ERROR\]|\[CRITICAL\]/i.test(line)) return "line-error";
  if (/\[WARNING\]/i.test(line)) return "line-warning";
  return "line-info";
}

export default function LogViewer() {
  const [log, setLog] = useState("");
  const [loading, setLoading] = useState(true);
  const [autoRefresh, setAutoRefresh] = useState(true);
  const ref = useRef(null);

  const fetchLogs = async () => {
    try {
      setLoading(true);
      const data = await api.getLogs(300);
      setLog(data.log || "");
    } catch {
      setLog("(could not fetch logs)");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchLogs();
  }, []);

  useEffect(() => {
    if (!autoRefresh) return;
    const id = setInterval(fetchLogs, 5000);
    return () => clearInterval(id);
  }, [autoRefresh]);

  // Auto-scroll to bottom on new content
  useEffect(() => {
    if (ref.current) {
      ref.current.scrollTop = ref.current.scrollHeight;
    }
  }, [log]);

  const lines = log.split("\n");
  const lineCounts = new Map();
  const keyedLines = lines.map((line) => {
    const count = (lineCounts.get(line) || 0) + 1;
    lineCounts.set(line, count);
    return { line, key: `${line}::${count}` };
  });

  return (
    <>
      <div style={{ display: "flex", alignItems: "center", gap: "1rem", marginBottom: "0.75rem" }}>
        <h3 className="section-title" style={{ marginBottom: 0 }}>
          Pipeline Logs
        </h3>
        <label style={{ display: "flex", alignItems: "center", gap: "0.4rem", fontSize: "0.8rem", color: "var(--text-muted)", cursor: "pointer" }}>
          <input
            type="checkbox"
            checked={autoRefresh}
            onChange={(e) => setAutoRefresh(e.target.checked)}
          />
          Auto-refresh (5s)
        </label>
        <button className="btn-secondary" onClick={fetchLogs} disabled={loading}>
          Refresh
        </button>
      </div>
      <div className="log-viewer" ref={ref}>
        {loading && !log ? (
          <span className="spinner" />
        ) : (
          keyedLines.map((entry) => (
            <div key={entry.key} className={classifyLine(entry.line)}>
              {entry.line}
            </div>
          ))
        )}
      </div>
    </>
  );
}
