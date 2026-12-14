import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { AlertTriangle, ChevronDown, ChevronUp, PlugZap, Search, X } from "lucide-react";
import { Link } from "react-router-dom";
import { api, fmt } from "./api";

// ------------------------------------------------------------------ app context (user, toasts)
export const AppCtx = createContext(null);
export const useApp = () => useContext(AppCtx);

export function useToasts() {
  const [toasts, setToasts] = useState([]);
  const push = useCallback((msg, kind = "info") => {
    const id = Math.random().toString(36).slice(2);
    setToasts((t) => [...t, { id, msg, kind }]);
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), kind === "error" ? 7000 : 4000);
  }, []);
  return { toasts, push };
}

export function Toasts({ toasts }) {
  return (
    <div className="toasts" role="status" aria-live="polite">
      {toasts.map((t) => <div key={t.id} className={`toast ${t.kind}`}>{t.msg}</div>)}
    </div>
  );
}

// ------------------------------------------------------------------ data hook
export function useApi(path, deps = [], { enabled = true } = {}) {
  const [state, setState] = useState({ data: null, error: null, loading: !!path && enabled });
  const [tick, setTick] = useState(0);
  useEffect(() => {
    if (!path || !enabled) return;
    const ctl = new AbortController();
    setState((s) => ({ ...s, loading: true, error: null }));
    api(path, { signal: ctl.signal })
      .then((data) => setState({ data, error: null, loading: false }))
      .catch((error) => { if (error.name !== "AbortError") setState({ data: null, error, loading: false }); });
    return () => ctl.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [path, enabled, tick, ...deps]);
  return { ...state, reload: () => setTick((t) => t + 1), setData: (d) => setState((s) => ({ ...s, data: typeof d === "function" ? d(s.data) : d })) };
}

// Run an action with loading state + toast on error.
export function useAction() {
  const { toast } = useApp();
  const [busy, setBusy] = useState(false);
  const run = useCallback(async (fn, okMsg) => {
    setBusy(true);
    try {
      const r = await fn();
      if (okMsg) toast(okMsg, "success");
      return r;
    } catch (e) {
      toast(e.message, "error");
      throw e;
    } finally {
      setBusy(false);
    }
  }, [toast]);
  return [busy, run];
}

// ------------------------------------------------------------------ small components
export const Spinner = () => <span className="spinner" aria-label="Loading" />;

export function Loading({ label = "Loading…" }) {
  return <div className="loading-page"><Spinner /><span>{label}</span></div>;
}

export function ErrorBox({ error, onRetry }) {
  if (!error) return null;
  if (error.code === "not_connected") return <NotConnected reason={error.message} />;
  return (
    <div className="notice danger row">
      <AlertTriangle size={16} /> <span>{error.message}</span>
      {onRetry && <button className="btn sm" onClick={onRetry}>Retry</button>}
    </div>
  );
}

export function NotConnected({ reason, title = "Data source not connected" }) {
  return (
    <div className="na-panel">
      <PlugZap size={18} />
      <div>
        <div style={{ color: "var(--text)", fontWeight: 600 }}>{title}</div>
        <div className="small">{reason}</div>
        <Link to="/settings/connections" className="small">Open Settings → Connections</Link>
      </div>
    </div>
  );
}

export function Card({ title, right, children, className = "", style }) {
  return (
    <section className={`card ${className}`} style={style}>
      {(title || right) && (
        <div className="card-head">
          {title && <h2>{title}</h2>}
          {right && <div className="right">{right}</div>}
        </div>
      )}
      {children}
    </section>
  );
}

export function PageHead({ title, sub, actions, crumbs }) {
  return (
    <div className="page-head">
      <div>
        {crumbs && <div className="crumbs">{crumbs}</div>}
        <h1>{title}</h1>
        {sub && <div className="sub">{sub}</div>}
      </div>
      {actions && <div className="actions">{actions}</div>}
    </div>
  );
}

export function Sev({ s }) {
  if (!s) return null;
  const l = String(s).toLowerCase();
  return <span className={`chip ${l}`}>{l[0].toUpperCase() + l.slice(1)}</span>;
}

const STATE_COLORS = {
  Pending: "amber", Approved: "blue", Rejected: "red", "In Progress": "purple", Implemented: "teal", Failed: "red",
  Verified: "green", "Saved for Later": "", "Revision Requested": "purple", "Not Started": "", "Manual Action Required": "amber",
  connected: "green", failed: "red", configured_untested: "amber", not_configured: "", success: "green", partial: "amber",
  running: "purple", queued: "blue", skipped: "", completed: "green", ok: "green", Completed: "green",
};
export function StateBadge({ s, label }) {
  return <span className={`badge ${STATE_COLORS[s] || ""}`}><span className="bdot" />{label || String(s || "—").replaceAll("_", " ")}</span>;
}

export function Basis({ b, source }) {
  const map = { verified: ["tag-verified", "Verified"], estimate: ["tag-estimate", "Estimate"], computed: ["muted", "Computed"], ai: ["tag-ai", "AI"], inference: ["tag-ai", "Inference"] };
  const [cls, label] = map[b] || ["muted", b];
  return <span className="src"><b className={cls}>{label}</b>{source ? ` · ${source}` : ""}</span>;
}

export function Delta({ v, lowerBetter = false, suffix = "%" }) {
  if (v === null || v === undefined) return <span className="delta flat">—</span>;
  const good = lowerBetter ? v < 0 : v > 0;
  const cls = v === 0 ? "flat" : good ? "up" : "down";
  return <span className={`delta ${cls}`}>{v > 0 ? "+" : ""}{v}{suffix}</span>;
}

export function Toggle({ on, onChange, disabled }) {
  return <button type="button" className={`toggle ${on ? "on" : ""}`} aria-pressed={on} disabled={disabled} onClick={() => onChange(!on)} />;
}

export function Tabs({ tabs, value, onChange }) {
  return (
    <div className="tabs" role="tablist">
      {tabs.map((t) => (
        <button key={t.key} role="tab" aria-selected={value === t.key} className={`tab ${value === t.key ? "active" : ""}`} onClick={() => onChange(t.key)}>
          {t.label}{t.n !== undefined && <span className="n">{t.n}</span>}
        </button>
      ))}
    </div>
  );
}

export function Seg({ options, value, onChange }) {
  return (
    <div className="seg">
      {options.map((o) => <button key={o.value} className={value === o.value ? "on" : ""} onClick={() => onChange(o.value)}>{o.label}</button>)}
    </div>
  );
}

export function Field({ label, hint, children }) {
  return <div className="field"><label>{label}</label>{children}{hint && <div className="hint">{hint}</div>}</div>;
}

export function Drawer({ open, onClose, title, children, actions }) {
  useEffect(() => {
    if (!open) return;
    const k = (e) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [open, onClose]);
  if (!open) return null;
  return (
    <>
      <div className="overlay" onClick={onClose} />
      <aside className="drawer" role="dialog" aria-modal="true">
        <div className="drawer-head"><div style={{ minWidth: 0, flex: 1 }}>{title}</div>{actions}<button className="icon-btn" onClick={onClose} aria-label="Close"><X size={16} /></button></div>
        <div className="drawer-body">{children}</div>
      </aside>
    </>
  );
}

export function Modal({ open, onClose, title, children, wide }) {
  if (!open) return null;
  return (
    <>
      <div className="overlay" onClick={onClose} />
      <div className={`modal ${wide ? "wide" : ""}`} role="dialog" aria-modal="true">
        <div className="row" style={{ marginBottom: 14 }}><h2 style={{ fontSize: 16 }}>{title}</h2><div className="spacer" /><button className="icon-btn" onClick={onClose} aria-label="Close"><X size={16} /></button></div>
        {children}
      </div>
    </>
  );
}

// ------------------------------------------------------------------ data table
export function DataTable({ columns, rows, pageSize = 25, search = true, searchKeys, onRowClick, empty = "No rows.", initialSort, toolbar, dense }) {
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const [sort, setSort] = useState(initialSort || null);
  const filtered = useMemo(() => {
    let r = rows || [];
    if (q) {
      const s = q.toLowerCase();
      const keys = searchKeys || columns.map((c) => c.key);
      r = r.filter((row) => keys.some((k) => String(row[k] ?? "").toLowerCase().includes(s)));
    }
    if (sort) {
      const col = columns.find((c) => c.key === sort.key);
      const get = col?.sortValue || ((row) => row[sort.key]);
      r = [...r].sort((a, b) => {
        const va = get(a), vb = get(b);
        if (va === vb) return 0;
        if (va === null || va === undefined) return 1;
        if (vb === null || vb === undefined) return -1;
        return (va > vb ? 1 : -1) * (sort.dir === "asc" ? 1 : -1);
      });
    }
    return r;
  }, [rows, q, sort, columns, searchKeys]);
  useEffect(() => setPage(1), [q, rows]);
  const pages = Math.max(1, Math.ceil(filtered.length / pageSize));
  const view = filtered.slice((page - 1) * pageSize, page * pageSize);
  return (
    <div className="stack" style={{ gap: 10 }}>
      {(search || toolbar) && (
        <div className="row">
          {search && (
            <div className="search" style={{ width: 300 }}><Search size={14} /><input placeholder="Filter…" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Filter rows" /></div>
          )}
          {toolbar}
          <div className="spacer" />
          <span className="muted small">{filtered.length.toLocaleString("en-IN")} rows</span>
        </div>
      )}
      <div className="table-wrap">
        <table className="t" style={dense ? { fontSize: 12.5 } : undefined}>
          <thead>
            <tr>
              {columns.map((c) => (
                <th key={c.key} className={`${c.num ? "num" : ""} ${c.sort !== false ? "sortable" : ""}`} style={{ width: c.width }}
                  onClick={() => c.sort !== false && setSort((s) => ({ key: c.key, dir: s?.key === c.key && s.dir === "desc" ? "asc" : "desc" }))}>
                  {c.label}{sort?.key === c.key && (sort.dir === "asc" ? <ChevronUp size={11} /> : <ChevronDown size={11} />)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {view.length === 0 && <tr><td colSpan={columns.length}><div className="empty">{empty}</div></td></tr>}
            {view.map((row, i) => (
              <tr key={row.id ?? i} className={onRowClick ? "clickable" : ""} onClick={onRowClick ? () => onRowClick(row) : undefined}>
                {columns.map((c) => <td key={c.key} className={c.num ? "num" : ""}>{c.render ? c.render(row) : (row[c.key] ?? "—")}</td>)}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {pages > 1 && (
        <div className="pager">
          <button className="btn xs" disabled={page <= 1} onClick={() => setPage(page - 1)}>Prev</button>
          <span>Page {page} of {pages}</span>
          <button className="btn xs" disabled={page >= pages} onClick={() => setPage(page + 1)}>Next</button>
        </div>
      )}
    </div>
  );
}

export function ScoreBar({ v, partial }) {
  if (v === null || v === undefined) return <span className="faint small">not scored</span>;
  return (
    <div className="row nowrap" style={{ gap: 8 }}>
      <div className="bar" style={{ width: 70 }}><i style={{ width: `${v}%` }} /></div>
      <span className="mono small">{v}</span>{partial && <span className="faint tiny" title="Some inputs missing">partial</span>}
    </div>
  );
}

export function KV({ items }) {
  return (
    <div className="grid" style={{ gridTemplateColumns: "160px 1fr", gap: "8px 14px", fontSize: 13 }}>
      {items.filter(Boolean).map(([k, v], i) => [<div key={`k${i}`} className="muted">{k}</div>, <div key={`v${i}`} className="break">{v ?? "—"}</div>])}
    </div>
  );
}

export function Url({ href, short = true }) {
  if (!href) return <span className="faint">—</span>;
  return <a className="url" href={href} target="_blank" rel="noreferrer noopener">{short ? fmt.short(href) : href}</a>;
}

export function useInterval(fn, ms, active = true) {
  const ref = useRef(fn);
  ref.current = fn;
  useEffect(() => {
    if (!active) return;
    const id = setInterval(() => ref.current(), ms);
    return () => clearInterval(id);
  }, [ms, active]);
}
