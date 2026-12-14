import { useState } from "react";
import { Eye, FileSpreadsheet, FileText, FileDown, GitCompare, Plus } from "lucide-react";
import { api, download, fmt } from "../api";
import { Basis, Card, DataTable, Delta, ErrorBox, Field, Loading, Modal, PageHead, StateBadge, useAction, useApi, useApp, useInterval } from "../ui";

const KINDS = [["daily", "Daily"], ["weekly", "Weekly"], ["monthly", "Monthly"], ["custom", "Custom date"], ["audit", "Complete SEO audit"]];

function Viewer({ id, onClose }) {
  const { data, loading, error } = useApi(id ? `/api/reports/${id}` : null, [id]);
  const d = data?.data || {};
  return (
    <Modal open={!!id} onClose={onClose} title={data ? `${data.kind} report · ${data.period_start} – ${data.period_end}` : "Report"} wide>
      {loading && <Loading />}<ErrorBox error={error} />
      {data && (
        <div className="stack">
          <div className="grid g4">{(d.kpis || []).map((k) => <div key={k.label} className="card flat kpi" style={{ minHeight: 96 }}><div className="kpi-label">{k.label}</div><div className="kpi-value" style={{ fontSize: 22 }}>{fmt.full(k.current, 2)}</div><Delta v={k.change_pct} lowerBetter={k.lower_is_better} /><div className="tiny faint">{k.source}</div></div>)}</div>
          <Card title="Executive summary" className="flat"><ul className="small">{(d.executive_summary?.bullets || []).map((b, i) => <li key={i}>{b}</li>)}</ul></Card>
          {[["seo_health", "SEO health"], ["technical_audit", "Technical audit"], ["search_performance", "Search performance"], ["keyword_rankings", "Rankings"], ["backlinks", "Backlinks"], ["competitors", "Competitors"], ["local_seo", "Local SEO"], ["pending_approvals", "Pending approvals"], ["implemented_changes", "Implemented changes"]].map(([k, l]) => (
            <div key={k} className="row small" style={{ borderBottom: "1px solid var(--border)", paddingBottom: 6 }}>
              <b style={{ width: 180 }}>{l}</b>{d[k]?.available === false ? <span className="muted">Not available — {d[k].reason}</span> : <span className="muted">{d[k]?.source}</span>}
            </div>))}
          <Card title="AI recommendations" className="flat"><ul className="small">{(d.ai_recommendations?.items || []).map((b, i) => <li key={i}>{b}</li>)}</ul></Card>
          <div className="row"><button className="btn primary" onClick={() => download(`/api/reports/${id}/download/pdf`, "report.pdf")}><FileText /> Download full PDF</button></div>
        </div>
      )}
    </Modal>
  );
}

export default function Reports() {
  const { can } = useApp();
  const [kind, setKind] = useState("");
  const { data, error, loading, reload } = useApi(`/api/reports?kind=${kind}`, [kind]);
  const [busy, run] = useAction();
  const [form, setForm] = useState({ kind: "monthly", start: "", end: "" });
  const [creating, setCreating] = useState(false);
  const [view, setView] = useState(null);
  const [sel, setSel] = useState([]);
  const [cmp, setCmp] = useState(null);
  const running = (data || []).some((r) => r.status === "running");
  useInterval(reload, 4000, running);
  return (
    <>
      <PageHead title="SEO Reports" sub="Branded PDF (OAKCRAFT FURNITURE — SEO Performance & Intelligence Report) with Excel and CSV exports. Daily, weekly and monthly reports are generated automatically, with no duplicates."
        actions={<>
          {sel.length === 2 && <button className="btn" onClick={() => run(() => api(`/api/reports/compare?a=${sel[0]}&b=${sel[1]}`)).then(setCmp)}><GitCompare /> Compare selected</button>}
          {can("generate_reports") && <button className="btn primary" onClick={() => setCreating(true)}><Plus /> Generate report</button>}
        </>} />
      <div className="row"><button className={`btn sm ${kind === "" ? "primary" : ""}`} onClick={() => setKind("")}>All</button>{KINDS.map(([k, l]) => <button key={k} className={`btn sm ${kind === k ? "primary" : ""}`} onClick={() => setKind(k)}>{l}</button>)}</div>
      <ErrorBox error={error} onRetry={reload} />
      {loading && !data ? <Loading /> : (
        <DataTable rows={data || []} pageSize={25} empty="No reports yet." columns={[
          { key: "sel", label: "", sort: false, render: (r) => r.status === "completed" && <input type="checkbox" checked={sel.includes(r.id)} onChange={(e) => setSel((s) => (e.target.checked ? [...s, r.id].slice(-2) : s.filter((x) => x !== r.id)))} aria-label="Select for comparison" /> },
          { key: "kind", label: "Report", render: (r) => <><b className="small">{KINDS.find((k) => k[0] === r.kind)?.[1] || r.kind}</b>{r.revision > 1 && <span className="tiny faint"> · rev {r.revision}</span>}</> },
          { key: "period_start", label: "Period", render: (r) => <span className="small">{fmt.date(r.period_start)} – {fmt.date(r.period_end)}</span> },
          { key: "generated_at", label: "Generated", render: (r) => <span className="small">{fmt.dt(r.generated_at)}<div className="tiny faint">{r.generated_by}</div></span> },
          { key: "pages", label: "Pages", num: true },
          { key: "status", label: "Status", render: (r) => <><StateBadge s={r.status} />{r.error && <div className="tiny" style={{ color: "var(--red)" }}>{r.error}</div>}</> },
          { key: "x", label: "Download / view", sort: false, render: (r) => r.status === "completed" && (
            <div className="row nowrap">
              <button className="btn xs" onClick={() => download(`/api/reports/${r.id}/download/pdf`, "report.pdf")}><FileText size={13} /> PDF</button>
              <button className="btn xs" onClick={() => download(`/api/reports/${r.id}/download/xlsx`, "report.xlsx")}><FileSpreadsheet size={13} /> Excel</button>
              <button className="btn xs" onClick={() => download(`/api/reports/${r.id}/download/csv`, "report-csv.zip")}><FileDown size={13} /> CSV</button>
              <button className="btn xs" onClick={() => setView(r.id)}><Eye size={13} /> Online</button>
            </div>) },
        ]} />
      )}
      <Modal open={creating} onClose={() => setCreating(false)} title="Generate report">
        <div className="stack">
          <Field label="Report type"><select className="select" value={form.kind} onChange={(e) => setForm({ ...form, kind: e.target.value })}>{KINDS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></Field>
          {(form.kind === "custom" || form.kind === "audit") && <div className="grid g2">
            <Field label="Start"><input className="input" type="date" value={form.start} onChange={(e) => setForm({ ...form, start: e.target.value })} /></Field>
            <Field label="End"><input className="input" type="date" value={form.end} onChange={(e) => setForm({ ...form, end: e.target.value })} /></Field></div>}
          <div className="small muted">Daily = yesterday · Weekly = last Mon–Sun · Monthly = last calendar month. Sections without connected data say so instead of showing numbers.</div>
          <button className="btn primary" disabled={busy || (form.kind === "custom" && (!form.start || !form.end))} onClick={() => run(() => api("/api/reports", { method: "POST", body: { kind: form.kind, start: form.start || null, end: form.end || null } }), "Generating — it will appear in the list.").then(() => { setCreating(false); reload(); })}>Generate</button>
        </div>
      </Modal>
      <Viewer id={view} onClose={() => setView(null)} />
      <Modal open={!!cmp} onClose={() => setCmp(null)} title="Report comparison" wide>
        {cmp && <div className="stack">
          <div className="small muted">Older: {cmp.older.kind} {cmp.older.period} · Newer: {cmp.newer.kind} {cmp.newer.period}</div>
          <DataTable search={false} rows={cmp.kpis} columns={[{ key: "metric", label: "Metric" }, { key: "older", label: "Older", num: true, render: (r) => fmt.full(r.older, 2) }, { key: "newer", label: "Newer", num: true, render: (r) => fmt.full(r.newer, 2) }, { key: "change_pct", label: "Change", num: true, render: (r) => <Delta v={r.change_pct} /> }]} />
          <h4>Audit issue changes</h4>
          <DataTable search={false} rows={cmp.issue_changes} empty="No change in issue counts." columns={[{ key: "issue", label: "Issue" }, { key: "older", label: "Older URLs", num: true }, { key: "newer", label: "Newer URLs", num: true }]} />
          <div className="tiny faint"><Basis b="computed" source="stored report snapshots" /></div>
        </div>}
      </Modal>
    </>
  );
}
