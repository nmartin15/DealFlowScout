import React from "react";

/* ── Helpers ──────────────────────────────────────────────────── */

function getHostname(url) {
  try {
    return new URL(url).hostname;
  } catch {
    return url;
  }
}

function plural(n, word) {
  return n === 1 ? word : `${word}s`;
}

const SEVERITY_CLASS = { high: "sev-high", medium: "sev-med", low: "sev-low" };

/* ── Sub-components ───────────────────────────────────────────── */

function ActionItems({ items, onNavigate }) {
  if (!items || items.length === 0) {
    return (
      <div className="insight-card insight-empty">
        <div className="insight-heading">Nothing needs attention right now.</div>
      </div>
    );
  }
  return (
    <div className="insight-card">
      <div className="insight-heading">Needs Your Attention</div>
      <ul className="action-list">
        {items.map((item, i) => (
          <li key={i} className={SEVERITY_CLASS[item.severity] || ""}>
            <span className="action-dot" />
            <span className="action-label">{item.label}</span>
            {item.filter && onNavigate && (
              <button
                className="action-link"
                onClick={() => onNavigate("companies", item.filter)}
              >
                View
              </button>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}

function TrendCards({ trends }) {
  if (!trends) return null;
  return (
    <div className="insight-card">
      <div className="insight-heading">Lead Flow</div>
      <div className="trend-row">
        <div className="trend-item">
          <div className="trend-value accent">{trends.added_24h}</div>
          <div className="trend-label">Last 24 h</div>
        </div>
        <div className="trend-item">
          <div className="trend-value">{trends.added_7d}</div>
          <div className="trend-label">Last 7 days</div>
        </div>
        <div className="trend-item">
          <div className="trend-value">{trends.added_30d}</div>
          <div className="trend-label">Last 30 days</div>
        </div>
      </div>
    </div>
  );
}

function PipelineFunnel({ funnel, total }) {
  if (!funnel || funnel.length === 0) return null;
  const maxCount = Math.max(...funnel.map((s) => s.count), 1);
  return (
    <div className="insight-card insight-wide">
      <div className="insight-heading">
        Pipeline Funnel
        <span className="insight-subtext">{total} total {plural(total, "lead")}</span>
      </div>
      <div className="funnel">
        {funnel.map((stage) => (
          <div key={stage.stage} className="funnel-stage">
            <div className="funnel-bar-wrap">
              <div
                className={`funnel-bar stage-${stage.stage.toLowerCase().replace(/\s+/g, "")}`}
                style={{ width: `${Math.max((stage.count / maxCount) * 100, 2)}%` }}
              />
            </div>
            <div className="funnel-info">
              <span className="funnel-name">{stage.stage}</span>
              <span className="funnel-count">{stage.count}</span>
              <span className="funnel-pct">{stage.pct_of_total}%</span>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

function SourceQuality({ sources }) {
  if (!sources || sources.length === 0) return null;
  return (
    <div className="insight-card">
      <div className="insight-heading">Source Quality</div>
      <table className="mini-table">
        <thead>
          <tr>
            <th>Source</th>
            <th>Leads</th>
            <th>Progressed</th>
            <th>Approved</th>
          </tr>
        </thead>
        <tbody>
          {sources.map((s) => (
            <tr key={s.source}>
              <td className="mini-source">{s.source}</td>
              <td>{s.total}</td>
              <td>
                {s.advanced}{" "}
                <span className="pct-badge">{s.pct_advanced}%</span>
              </td>
              <td>
                {s.approved}{" "}
                <span className="pct-badge green">{s.pct_approved}%</span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function SectorInsights({ sectors }) {
  if (!sectors || sectors.length === 0) return null;
  const maxTotal = Math.max(...sectors.map((s) => s.total), 1);
  return (
    <div className="insight-card">
      <div className="insight-heading">Sectors</div>
      <div className="sector-bars">
        {sectors.map((s) => (
          <div key={s.sector} className="sector-row">
            <div className="sector-name">{s.sector}</div>
            <div className="sector-bar-track">
              <div
                className="sector-bar-fill"
                style={{ width: `${(s.total / maxTotal) * 100}%` }}
              />
              {s.approved > 0 && (
                <div
                  className="sector-bar-approved"
                  style={{ width: `${(s.approved / maxTotal) * 100}%` }}
                />
              )}
            </div>
            <div className="sector-nums">
              <span>{s.total}</span>
              {s.approved > 0 && (
                <span className="sector-approved">{s.approved} approved</span>
              )}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

function TopProspects({ prospects }) {
  if (!prospects || prospects.length === 0) return null;
  return (
    <div className="insight-card insight-wide">
      <div className="insight-heading">Top Prospects</div>
      <div className="prospects-grid">
        {prospects.map((p, i) => (
          <div key={i} className="prospect-card">
            <div className="prospect-header">
              <span className="prospect-name">{p.company_name}</span>
              {p.website_url && (
                <a
                  href={p.website_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="prospect-link"
                >
                  {getHostname(p.website_url)}
                </a>
              )}
            </div>
            <div className="prospect-desc">{p.description}</div>
            <div className="prospect-meta">
              <span className={`status-pill ${(p.status || "").toLowerCase().replace(/\s+/g, "")}`}>
                {p.status || "?"}
              </span>
              <span className="prospect-tag">{p.sector}</span>
              <span className="prospect-tag">{p.source}</span>
              {p.upvotes > 0 && (
                <span className="prospect-signal">{p.upvotes} upvotes</span>
              )}
              {p.comments > 0 && (
                <span className="prospect-signal">{p.comments} comments</span>
              )}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

/* ── Main component ───────────────────────────────────────────── */

export default function StatusCards({ stats, loading, onNavigate }) {
  if (loading || !stats) {
    return (
      <div className="loading-state">
        <span className="spinner" />
      </div>
    );
  }

  if (stats.error) {
    return <div className="error-state">Could not load stats: {stats.error}</div>;
  }

  return (
    <div className="insights-panel">
      {/* Row 1: Action items + Trends */}
      <div className="insights-row">
        <ActionItems items={stats.action_items} onNavigate={onNavigate} />
        <TrendCards trends={stats.trends} />
      </div>

      {/* Row 2: Funnel */}
      <PipelineFunnel funnel={stats.funnel} total={stats.total ?? 0} />

      {/* Row 3: Source quality + Sectors */}
      <div className="insights-row">
        <SourceQuality sources={stats.source_quality} />
        <SectorInsights sectors={stats.sector_insights} />
      </div>

      {/* Row 4: Top prospects */}
      <TopProspects prospects={stats.top_prospects} />
    </div>
  );
}
