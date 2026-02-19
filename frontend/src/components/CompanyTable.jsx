import React, { useState, useEffect, useCallback } from "react";
import { api } from "../api";

const PAGE_SIZE = 50;
const EDITABLE_FIELDS = ["status", "email_address", "notes"];
const STATUS_OPTIONS = ["New", "NeedsDomain", "DomainReady", "Enriched", "Verified", "Approved", "Sent", "Replied"];
const SAVED_VIEWS_KEY = "dealflow.companyTable.savedViews.v1";
const SORT_FIELDS = [
  { value: "scraped_date", label: "Scraped Date" },
  { value: "company_name", label: "Company" },
  { value: "status", label: "Status" },
  { value: "source", label: "Source" },
  { value: "sector", label: "Sector" },
];

const COLUMNS = [
  { key: "company_name", label: "Company" },
  { key: "website_url", label: "Website" },
  { key: "sector", label: "Sector" },
  { key: "source", label: "Source" },
  { key: "status", label: "Status" },
  { key: "email_address", label: "Email" },
  { key: "first_name", label: "First Name" },
  { key: "last_name", label: "Last Name" },
  { key: "description", label: "Description" },
  { key: "notes", label: "Notes" },
  { key: "scraped_date", label: "Scraped" },
];

function StatusPill({ status }) {
  const cls = (status || "").toLowerCase().replace(/\s+/g, "");
  return <span className={`status-pill ${cls}`}>{status || "?"}</span>;
}

function getHostname(url) {
  try {
    return new URL(url).hostname;
  } catch {
    return url;
  }
}

function pickDraft(company) {
  return {
    status: company.status || "",
    email_address: company.email_address || "",
    notes: company.notes || "",
  };
}

function rowKey(company) {
  if (company?.id) return `id:${company.id}`;
  return `tmp:${company?.company_name || ""}|${company?.website_url || ""}|${company?.scraped_date || ""}`;
}

export default function CompanyTable({ initialFilters, onFiltersConsumed }) {
  const [companies, setCompanies] = useState([]);
  const [total, setTotal] = useState(0);
  const [offset, setOffset] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [editingById, setEditingById] = useState({});
  const [draftById, setDraftById] = useState({});
  const [savingById, setSavingById] = useState({});
  const [rowErrorById, setRowErrorById] = useState({});
  const [selectedById, setSelectedById] = useState({});
  const [bulkStatus, setBulkStatus] = useState("DomainReady");
  const [bulkBusy, setBulkBusy] = useState(false);
  const [bulkMsg, setBulkMsg] = useState("");
  const [enrichingById, setEnrichingById] = useState({});

  // Filters
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [sourceFilter, setSourceFilter] = useState("");
  const [sectorFilter, setSectorFilter] = useState("");
  const [hasEmailFilter, setHasEmailFilter] = useState("any");
  const [hasDomainFilter, setHasDomainFilter] = useState("any");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [sortBy, setSortBy] = useState("scraped_date");
  const [sortDir, setSortDir] = useState("desc");
  const [savedViews, setSavedViews] = useState([]);
  const [viewName, setViewName] = useState("");
  const [selectedViewName, setSelectedViewName] = useState("");

  const fetchData = useCallback(async () => {
    try {
      setLoading(true);
      setError(null);
      const res = await api.getCompanies({
        search: search || undefined,
        status: statusFilter || undefined,
        source: sourceFilter || undefined,
        sector: sectorFilter || undefined,
        has_email: hasEmailFilter === "any" ? undefined : hasEmailFilter,
        has_domain: hasDomainFilter === "any" ? undefined : hasDomainFilter,
        date_from: dateFrom || undefined,
        date_to: dateTo || undefined,
        sort_by: sortBy,
        sort_dir: sortDir,
        limit: PAGE_SIZE,
        offset,
      });
      setCompanies(res.companies || []);
      setTotal(res.total || 0);
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  }, [
    search,
    statusFilter,
    sourceFilter,
    sectorFilter,
    hasEmailFilter,
    hasDomainFilter,
    dateFrom,
    dateTo,
    sortBy,
    sortDir,
    offset,
  ]);

  useEffect(() => {
    fetchData();
  }, [fetchData]);

  // Apply initial filters passed from Overview action items
  useEffect(() => {
    if (!initialFilters || !onFiltersConsumed) return;
    const f = onFiltersConsumed();
    if (!f) return;
    if (f.status)     setStatusFilter(f.status);
    if (f.source)     setSourceFilter(f.source);
    if (f.sector)     setSectorFilter(f.sector);
    if (f.search)     setSearch(f.search);
    if (f.has_email)  setHasEmailFilter(f.has_email);
    if (f.has_domain) setHasDomainFilter(f.has_domain);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initialFilters]);

  // Reset to page 1 when filters change
  useEffect(() => {
    setOffset(0);
  }, [search, statusFilter, sourceFilter, sectorFilter, hasEmailFilter, hasDomainFilter, dateFrom, dateTo, sortBy, sortDir]);

  useEffect(() => {
    try {
      const raw = localStorage.getItem(SAVED_VIEWS_KEY);
      if (!raw) return;
      const parsed = JSON.parse(raw);
      if (Array.isArray(parsed)) {
        setSavedViews(parsed.filter((v) => v && typeof v.name === "string" && typeof v.filters === "object"));
      }
    } catch {
      setSavedViews([]);
    }
  }, []);

  useEffect(() => {
    const currentIds = new Set(companies.map((c) => c.id).filter(Boolean));
    setSelectedById((prev) => {
      const next = {};
      for (const id of Object.keys(prev)) {
        if (prev[id] && currentIds.has(id)) {
          next[id] = true;
        }
      }
      return next;
    });
  }, [companies]);

  const startEdit = useCallback((company) => {
    if (!company?.id) return;
    setEditingById((prev) => ({ ...prev, [company.id]: true }));
    setDraftById((prev) => ({ ...prev, [company.id]: pickDraft(company) }));
    setRowErrorById((prev) => ({ ...prev, [company.id]: null }));
  }, []);

  const cancelEdit = useCallback((companyId) => {
    setEditingById((prev) => {
      const next = { ...prev };
      delete next[companyId];
      return next;
    });
    setDraftById((prev) => {
      const next = { ...prev };
      delete next[companyId];
      return next;
    });
    setRowErrorById((prev) => ({ ...prev, [companyId]: null }));
  }, []);

  const setDraftValue = useCallback((companyId, field, value) => {
    setDraftById((prev) => ({
      ...prev,
      [companyId]: {
        ...(prev[companyId] || {}),
        [field]: value,
      },
    }));
  }, []);

  const computeChangedFields = useCallback((company, draft) => {
    const changes = {};
    for (const field of EDITABLE_FIELDS) {
      const before = company[field] || "";
      const after = draft[field] || "";
      if (before !== after) {
        changes[field] = after;
      }
    }
    return changes;
  }, []);

  const saveEdit = useCallback(async (company) => {
    const companyId = company?.id;
    if (!companyId) return;

    const draft = draftById[companyId] || pickDraft(company);
    const changes = computeChangedFields(company, draft);
    if (Object.keys(changes).length === 0) {
      cancelEdit(companyId);
      return;
    }

    let rollbackCompany = null;
    setSavingById((prev) => ({ ...prev, [companyId]: true }));
    setRowErrorById((prev) => ({ ...prev, [companyId]: null }));

    setCompanies((prev) => prev.map((c) => {
      if (c.id !== companyId) return c;
      rollbackCompany = c;
      return { ...c, ...changes };
    }));

    try {
      const res = await api.patchCompany(companyId, changes);
      const updated = res?.company || { ...company, ...changes };
      setCompanies((prev) =>
        prev.map((c) => (c.id === companyId ? { ...c, ...updated } : c)),
      );
      cancelEdit(companyId);
    } catch (e) {
      setCompanies((prev) => prev.map((c) => (
        c.id === companyId ? (rollbackCompany || c) : c
      )));
      setRowErrorById((prev) => ({ ...prev, [companyId]: e.message || "Could not save changes" }));
    } finally {
      setSavingById((prev) => ({ ...prev, [companyId]: false }));
    }
  }, [cancelEdit, computeChangedFields, draftById]);

  const selectedIds = Object.keys(selectedById).filter((id) => selectedById[id]);
  const selectableIds = companies.map((c) => c.id).filter(Boolean);
  const allVisibleSelected = selectableIds.length > 0 && selectableIds.every((id) => selectedById[id]);

  const toggleSelectAllVisible = useCallback(() => {
    setSelectedById((prev) => {
      const next = { ...prev };
      if (allVisibleSelected) {
        for (const id of selectableIds) {
          delete next[id];
        }
      } else {
        for (const id of selectableIds) {
          next[id] = true;
        }
      }
      return next;
    });
  }, [allVisibleSelected, selectableIds]);

  const toggleSelected = useCallback((id, checked) => {
    setSelectedById((prev) => {
      const next = { ...prev };
      if (checked) {
        next[id] = true;
      } else {
        delete next[id];
      }
      return next;
    });
  }, []);

  const applyBulkStatus = useCallback(async (clearStatus = false) => {
    if (selectedIds.length === 0 || bulkBusy) return;
    setBulkBusy(true);
    setBulkMsg("");
    try {
      const payload = clearStatus
        ? { scraped_ids: selectedIds, clear_status: true }
        : { scraped_ids: selectedIds, status: bulkStatus };
      const res = await api.bulkUpdateCompanies(payload);
      setBulkMsg(`Updated ${res.updated_count} row(s). Failed: ${res.failed_count}.`);
      await fetchData();
      setSelectedById({});
    } catch (e) {
      setBulkMsg(e.message || "Bulk update failed");
    } finally {
      setBulkBusy(false);
    }
  }, [bulkBusy, bulkStatus, fetchData, selectedIds]);

  const enrichSingle = useCallback(async (company) => {
    const companyId = company?.id;
    if (!companyId) return;
    setEnrichingById((prev) => ({ ...prev, [companyId]: true }));
    setRowErrorById((prev) => ({ ...prev, [companyId]: null }));
    try {
      const res = await api.enrichSingle(companyId);
      const r = res?.result || {};
      if (r.outcome === "enriched" && r.email) {
        setCompanies((prev) =>
          prev.map((c) =>
            c.id === companyId
              ? { ...c, email_address: r.email, status: "Enriched" }
              : c,
          ),
        );
      } else {
        setRowErrorById((prev) => ({
          ...prev,
          [companyId]: `Hunter: ${r.reason || r.outcome || "no result"}`,
        }));
      }
    } catch (e) {
      setRowErrorById((prev) => ({
        ...prev,
        [companyId]: e.message || "Enrichment failed",
      }));
    } finally {
      setEnrichingById((prev) => ({ ...prev, [companyId]: false }));
    }
  }, []);

  const enrichBulk = useCallback(async () => {
    if (selectedIds.length === 0 || bulkBusy) return;
    setBulkBusy(true);
    setBulkMsg("");
    try {
      const res = await api.enrichBulk(selectedIds);
      setBulkMsg(
        `Enriched ${res.enriched_count}/${res.total}. Skipped: ${res.skipped_count}. Errors: ${res.error_count}.`,
      );
      await fetchData();
      setSelectedById({});
    } catch (e) {
      setBulkMsg(e.message || "Bulk enrichment failed");
    } finally {
      setBulkBusy(false);
    }
  }, [bulkBusy, fetchData, selectedIds]);

  const applyNeedsAttentionPreset = useCallback(() => {
    setStatusFilter("");
    setSourceFilter("");
    setSectorFilter("");
    setSearch("");
    setHasEmailFilter("false");
    setHasDomainFilter("any");
    setDateFrom("");
    setDateTo("");
    setSortBy("scraped_date");
    setSortDir("desc");
    setBulkMsg("");
  }, []);

  const currentFilters = {
    search,
    statusFilter,
    sourceFilter,
    sectorFilter,
    hasEmailFilter,
    hasDomainFilter,
    dateFrom,
    dateTo,
    sortBy,
    sortDir,
  };

  const saveCurrentView = useCallback(() => {
    const name = viewName.trim();
    if (!name) {
      setBulkMsg("Provide a view name before saving.");
      return;
    }
    setSavedViews((prev) => {
      const withoutExisting = prev.filter((v) => v.name !== name);
      const next = [...withoutExisting, { name, filters: { ...currentFilters } }];
      localStorage.setItem(SAVED_VIEWS_KEY, JSON.stringify(next));
      return next;
    });
    setSelectedViewName(name);
    setViewName("");
    setBulkMsg(`Saved view "${name}".`);
  }, [currentFilters, viewName]);

  const loadSelectedView = useCallback(() => {
    const view = savedViews.find((v) => v.name === selectedViewName);
    if (!view) return;
    const f = view.filters || {};
    setSearch(f.search || "");
    setStatusFilter(f.statusFilter || "");
    setSourceFilter(f.sourceFilter || "");
    setSectorFilter(f.sectorFilter || "");
    setHasEmailFilter(f.hasEmailFilter || "any");
    setHasDomainFilter(f.hasDomainFilter || "any");
    setDateFrom(f.dateFrom || "");
    setDateTo(f.dateTo || "");
    setSortBy(f.sortBy || "scraped_date");
    setSortDir(f.sortDir || "desc");
    setBulkMsg(`Loaded view "${view.name}".`);
  }, [savedViews, selectedViewName]);

  const deleteSelectedView = useCallback(() => {
    if (!selectedViewName) return;
    setSavedViews((prev) => {
      const next = prev.filter((v) => v.name !== selectedViewName);
      localStorage.setItem(SAVED_VIEWS_KEY, JSON.stringify(next));
      return next;
    });
    setBulkMsg(`Deleted view "${selectedViewName}".`);
    setSelectedViewName("");
  }, [selectedViewName]);

  return (
    <>
      <div className="filters">
        <input
          placeholder="Search companies..."
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          style={{ minWidth: "200px" }}
        />
        <select value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)}>
          <option value="">All Statuses</option>
          <option value="New">New</option>
          <option value="NeedsDomain">NeedsDomain</option>
          <option value="DomainReady">DomainReady</option>
          <option value="Enriched">Enriched</option>
          <option value="Verified">Verified</option>
          <option value="Approved">Approved</option>
        </select>
        <select value={sourceFilter} onChange={(e) => setSourceFilter(e.target.value)}>
          <option value="">All Sources</option>
          <option value="ProductHunt">ProductHunt</option>
          <option value="HackerNews">HackerNews</option>
          <option value="YC">YC</option>
        </select>
        <input
          placeholder="Sector..."
          value={sectorFilter}
          onChange={(e) => setSectorFilter(e.target.value)}
          style={{ minWidth: "140px" }}
        />
        <select value={hasEmailFilter} onChange={(e) => setHasEmailFilter(e.target.value)}>
          <option value="any">Email: Any</option>
          <option value="true">Email: Present</option>
          <option value="false">Email: Missing</option>
        </select>
        <select value={hasDomainFilter} onChange={(e) => setHasDomainFilter(e.target.value)}>
          <option value="any">Domain: Any</option>
          <option value="true">Domain: Present</option>
          <option value="false">Domain: Missing</option>
        </select>
        <input
          type="date"
          value={dateFrom}
          onChange={(e) => setDateFrom(e.target.value)}
          title="Date from"
        />
        <input
          type="date"
          value={dateTo}
          onChange={(e) => setDateTo(e.target.value)}
          title="Date to"
        />
        <select value={sortBy} onChange={(e) => setSortBy(e.target.value)}>
          {SORT_FIELDS.map((s) => (
            <option key={s.value} value={s.value}>Sort: {s.label}</option>
          ))}
        </select>
        <select value={sortDir} onChange={(e) => setSortDir(e.target.value)}>
          <option value="desc">Desc</option>
          <option value="asc">Asc</option>
        </select>
        <button className="btn-secondary" onClick={applyNeedsAttentionPreset}>
          Needs Attention
        </button>
        <button className="btn-secondary" onClick={fetchData}>
          Reload
        </button>
      </div>
      <div className="bulk-bar">
        <input
          className="row-input"
          style={{ maxWidth: "220px" }}
          placeholder="Saved view name"
          value={viewName}
          onChange={(e) => setViewName(e.target.value)}
        />
        <button className="btn-secondary" onClick={saveCurrentView}>Save View</button>
        <select
          className="row-input"
          style={{ maxWidth: "220px" }}
          value={selectedViewName}
          onChange={(e) => setSelectedViewName(e.target.value)}
        >
          <option value="">Load saved view...</option>
          {savedViews.map((v) => (
            <option key={v.name} value={v.name}>{v.name}</option>
          ))}
        </select>
        <button className="btn-secondary" onClick={loadSelectedView} disabled={!selectedViewName}>Load</button>
        <button className="btn-secondary" onClick={deleteSelectedView} disabled={!selectedViewName}>Delete</button>
      </div>
      <div className="bulk-bar">
        <span className="bulk-meta">{selectedIds.length} selected</span>
        <select
          value={bulkStatus}
          onChange={(e) => setBulkStatus(e.target.value)}
          disabled={bulkBusy}
          className="row-input"
          style={{ maxWidth: "180px" }}
        >
          {STATUS_OPTIONS.map((status) => (
            <option key={status} value={status}>{status}</option>
          ))}
        </select>
        <button
          className="btn-secondary"
          onClick={() => applyBulkStatus(false)}
          disabled={selectedIds.length === 0 || bulkBusy}
        >
          {bulkBusy ? "Applying..." : "Set Status"}
        </button>
        <button
          className="btn-secondary"
          onClick={() => applyBulkStatus(true)}
          disabled={selectedIds.length === 0 || bulkBusy}
        >
          Clear Status
        </button>
        <button
          className="btn-secondary"
          onClick={enrichBulk}
          disabled={selectedIds.length === 0 || bulkBusy}
          title="Run Hunter enrichment on selected rows"
        >
          {bulkBusy ? "Enriching..." : "Enrich Selected"}
        </button>
        {bulkMsg ? <span className="bulk-msg">{bulkMsg}</span> : null}
      </div>

      {error && <div className="error-state">{error}</div>}

      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>
                <input
                  type="checkbox"
                  checked={allVisibleSelected}
                  onChange={toggleSelectAllVisible}
                  aria-label="Select all visible rows"
                />
              </th>
              {COLUMNS.map((col) => (
                <th key={col.key}>{col.label}</th>
              ))}
              <th>Actions</th>
            </tr>
          </thead>
          <tbody>
            {loading ? (
              <tr>
                <td colSpan={COLUMNS.length + 2} style={{ textAlign: "center", padding: "2rem" }}>
                  <span className="spinner" />
                </td>
              </tr>
            ) : companies.length === 0 ? (
              <tr>
                <td colSpan={COLUMNS.length + 2} style={{ textAlign: "center", padding: "2rem", color: "var(--text-muted)" }}>
                  No companies found
                </td>
              </tr>
            ) : (
              companies.map((c) => (
                <tr key={rowKey(c)}>
                  <td>
                    <input
                      type="checkbox"
                      disabled={!c.id}
                      checked={!!selectedById[c.id]}
                      onChange={(e) => toggleSelected(c.id, e.target.checked)}
                      aria-label={`Select ${c.company_name || "row"}`}
                    />
                  </td>
                  {COLUMNS.map((col) => (
                    <td key={col.key}>
                      {col.key === "status" && editingById[c.id] ? (
                        <select
                          value={(draftById[c.id]?.status ?? c.status ?? "")}
                          onChange={(e) => setDraftValue(c.id, "status", e.target.value)}
                          disabled={!!savingById[c.id]}
                          className="row-input"
                        >
                          <option value="">(empty)</option>
                          {STATUS_OPTIONS.map((status) => (
                            <option key={status} value={status}>{status}</option>
                          ))}
                          {!STATUS_OPTIONS.includes(c.status) && c.status ? (
                            <option value={c.status}>{c.status}</option>
                          ) : null}
                        </select>
                      ) : col.key === "status" ? (
                        <StatusPill status={c[col.key]} />
                      ) : col.key === "email_address" && editingById[c.id] ? (
                        <input
                          className="row-input"
                          type="email"
                          value={(draftById[c.id]?.email_address ?? c.email_address ?? "")}
                          onChange={(e) => setDraftValue(c.id, "email_address", e.target.value)}
                          disabled={!!savingById[c.id]}
                        />
                      ) : col.key === "notes" && editingById[c.id] ? (
                        <input
                          className="row-input"
                          type="text"
                          value={(draftById[c.id]?.notes ?? c.notes ?? "")}
                          onChange={(e) => setDraftValue(c.id, "notes", e.target.value)}
                          disabled={!!savingById[c.id]}
                        />
                      ) : col.key === "website_url" && c[col.key] ? (
                        <a
                          href={c[col.key]}
                          target="_blank"
                          rel="noopener noreferrer"
                          style={{ color: "var(--accent)" }}
                        >
                          {getHostname(c[col.key])}
                        </a>
                      ) : (
                        c[col.key] || ""
                      )}
                    </td>
                  ))}
                  <td>
                    {c.id ? (
                      <div className="row-actions">
                        {editingById[c.id] ? (
                          <>
                            <button
                              className="btn-secondary"
                              onClick={() => saveEdit(c)}
                              disabled={!!savingById[c.id]}
                            >
                              {savingById[c.id] ? "Saving..." : "Save"}
                            </button>
                            <button
                              className="btn-secondary"
                              onClick={() => cancelEdit(c.id)}
                              disabled={!!savingById[c.id]}
                            >
                              Cancel
                            </button>
                          </>
                        ) : (
                          <>
                            <button className="btn-secondary" onClick={() => startEdit(c)}>
                              Edit
                            </button>
                            <button
                              className="btn-secondary"
                              onClick={() => enrichSingle(c)}
                              disabled={!!enrichingById[c.id]}
                              title="Run Hunter enrichment"
                            >
                              {enrichingById[c.id] ? "..." : "Enrich"}
                            </button>
                          </>
                        )}
                      </div>
                    ) : (
                      <span style={{ color: "var(--text-muted)" }}>No ID</span>
                    )}
                    {rowErrorById[c.id] ? (
                      <div className="row-error">{rowErrorById[c.id]}</div>
                    ) : null}
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>

      <div className="pagination">
        <span className="info">
          Showing {offset + 1}–{Math.min(offset + PAGE_SIZE, total)} of {total}
        </span>
        <div className="btn-group">
          <button
            className="btn-secondary"
            disabled={offset === 0}
            onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}
          >
            Previous
          </button>
          <button
            className="btn-secondary"
            disabled={offset + PAGE_SIZE >= total}
            onClick={() => setOffset(offset + PAGE_SIZE)}
          >
            Next
          </button>
        </div>
      </div>
    </>
  );
}
