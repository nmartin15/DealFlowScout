import React, { useState, useEffect, useCallback } from "react";
import { api } from "./api";
import StatusCards from "./components/StatusCards";
import LastRun from "./components/LastRun";
import RunControls from "./components/RunControls";
import CompanyTable from "./components/CompanyTable";
import LogViewer from "./components/LogViewer";

const TABS = [
  { id: "overview", label: "Overview" },
  { id: "companies", label: "Companies" },
  { id: "logs", label: "Logs" },
];

export default function App() {
  const [tab, setTab] = useState("overview");
  const [stats, setStats] = useState(null);
  const [lastRun, setLastRun] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [pendingFilters, setPendingFilters] = useState(null);

  const refresh = useCallback(async () => {
    try {
      setLoading(true);
      setError(null);
      const [s, r] = await Promise.all([api.getStats(), api.getStatus()]);
      setStats(s);
      setLastRun(r);
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    refresh();
    // Auto-refresh every 30s
    const id = setInterval(refresh, 30_000);
    return () => clearInterval(id);
  }, [refresh]);

  // Navigate from insight action items to filtered Companies tab
  const handleNavigate = useCallback((targetTab, filters) => {
    if (targetTab === "companies" && filters) {
      setPendingFilters(filters);
    }
    setTab(targetTab);
  }, []);

  // Once CompanyTable consumes the pending filters, clear them
  const consumeFilters = useCallback(() => {
    const f = pendingFilters;
    setPendingFilters(null);
    return f;
  }, [pendingFilters]);

  return (
    <div className="app">
      <header>
        <div className="logo">
          <div className="logo-icon">M</div>
          <div>
            <h1>MoltBot Dashboard</h1>
            <div className="subtitle">Deal Flow Pipeline</div>
          </div>
        </div>
        <button className="btn-secondary" onClick={refresh} disabled={loading}>
          {loading ? <span className="spinner" /> : "Refresh"}
        </button>
      </header>

      <div className="tabs">
        {TABS.map((t) => (
          <button
            key={t.id}
            className={tab === t.id ? "active" : ""}
            onClick={() => setTab(t.id)}
          >
            {t.label}
          </button>
        ))}
      </div>

      {error && <div className="error-state">Error: {error}</div>}

      {tab === "overview" && (
        <>
          <LastRun data={lastRun} loading={loading} />
          <RunControls onRunComplete={refresh} />
          <StatusCards stats={stats} loading={loading} onNavigate={handleNavigate} />
        </>
      )}

      {tab === "companies" && (
        <CompanyTable initialFilters={pendingFilters} onFiltersConsumed={consumeFilters} />
      )}

      {tab === "logs" && <LogViewer />}
    </div>
  );
}
