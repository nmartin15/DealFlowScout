import React, { useState, useEffect, useRef } from "react";
import { api } from "../api";

export default function RunControls({ onRunComplete }) {
  const [source, setSource] = useState("daily");
  const [dryRun, setDryRun] = useState(false);
  const [running, setRunning] = useState(false);
  const [message, setMessage] = useState("");
  const [isError, setIsError] = useState(false);
  const pollRef = useRef(null);

  // Poll run status while a run is active
  useEffect(() => {
    if (!running) return;
    pollRef.current = setInterval(async () => {
      try {
        const { running: stillRunning } = await api.getRunStatus();
        if (!stillRunning) {
          setRunning(false);
          setMessage("Run complete. Refreshing...");
          setIsError(false);
          clearInterval(pollRef.current);
          // Give the status file a moment to be written
          setTimeout(() => {
            onRunComplete?.();
            setMessage("");
          }, 1500);
        }
      } catch {
        // ignore polling errors
      }
    }, 3000);
    return () => clearInterval(pollRef.current);
  }, [running, onRunComplete]);

  const handleRun = async () => {
    try {
      setRunning(true);
      setMessage("");
      setIsError(false);
      const res = await api.triggerRun(source, dryRun);
      setMessage(res.message);
    } catch (e) {
      setRunning(false);
      setMessage(e.message);
      setIsError(true);
    }
  };

  return (
    <div className="run-controls">
      <select value={source} onChange={(e) => setSource(e.target.value)}>
        <option value="daily">Daily (PH + HN)</option>
        <option value="yc">YC Only</option>
        <option value="all">All Sources</option>
      </select>

      <label style={{ display: "flex", alignItems: "center", gap: "0.4rem", fontSize: "0.85rem", color: "var(--text-muted)", cursor: "pointer" }}>
        <input
          type="checkbox"
          checked={dryRun}
          onChange={(e) => setDryRun(e.target.checked)}
        />
        Dry run
      </label>

      <button className="btn-primary" onClick={handleRun} disabled={running}>
        {running ? (
          <>
            <span className="spinner" style={{ marginRight: "0.5rem" }} />
            Running...
          </>
        ) : (
          "Run Pipeline"
        )}
      </button>

      {message && (
        <span className={`run-msg ${isError ? "error" : ""}`}>{message}</span>
      )}
    </div>
  );
}
