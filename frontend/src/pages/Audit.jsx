import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Bot, Download, FileSpreadsheet, FileText, PlayCircle, Sparkles, Wand2 } from "lucide-react";
import { api, download, fmt } from "../api";
import { BANDS, Gauge, bandOf } from "../charts";
import { Card, DataTable, Drawer, ErrorBox, KV, Loading, PageHead, Sev, StateBadge, Tabs, Url, useAction, useApi, useApp, useInterval } from "../ui";

const SEVS = ["critical", "high", "medium", "low"];

export function IssueDrawer({ issue, onClose, onChanged }) {
  const { can } = useApp();
  const nav = useNavigate();
  const [busy, run] = useAction();
  const [expl, setExpl] = useState(issue?.ai_explanation || "");
  useEffect(() => setExpl(issue?.ai_explanation || ""), [issue]);
  if (!issue) return null;
  const explain = () => run(() => api(`/api/issues/${issue.id}/explain`, { method: "POST" })).then((r) => setExpl(r.explanation));
  const prepare = () => run(() => api(`/api/issues/${issue.id}/prepare-fix`, { method: "POST" }), "Proposal created — it is waiting for approval.")
    .then((p) => { onChanged?.(); nav(`/approvals?open=${p.id}`); });
  return (
    <Drawer open onClose={onClose} title={<><div className="tiny muted mono">{issue.issue_id}</div><div style={{ fontWeight: 650 }}>{issue.name}</div></>}>
      <div className="row"><Sev s={issue.severity} /><span className="badge">{issue.category_label}</span><span className="badge">Priority {issue.priority}</span></div>
      <KV items={[["Affected URL", <Url href={issue.url} short={false} />], ["Description", issue.description], ["SEO impact", issue.impact],
        ["Recommended fix", issue.solution], ["Where to fix (Shopify)", issue.implementation],
        ["Approval status", <StateBadge s={issue.approval_status} />], ["Verification status", <StateBadge s={issue.verification_status} />]]} />
      {issue.detail && Object.keys(issue.detail).length > 0 && (
        <Card title="Evidence from the crawl" className="flat"><pre className="mono small break" style={{ whiteSpace: "pre-wrap", margin: 0 }}>{JSON.stringify(issue.detail, null, 2)}</pre></Card>
      )}
      <Card title="AI explanation" className="flat ai-panel" right={can("use_ai") && <button className="btn sm" disabled={busy} onClick={explain}><Bot /> Explain</button>}>
        {expl ? <div className="small">{expl}<div className="tiny faint" style={{ marginTop: 6 }}>AI explanation</div></div> : <div className="small muted">Ask Claude to explain this issue for this specific page.</div>}
      </Card>
      <Card title="Proposed change" className="flat">
        {issue.proposal ? (
          <div className="stack" style={{ gap: 8 }}>
            <div className="row"><span className="mono small">{issue.proposal.change_code}</span><StateBadge s={issue.proposal.state} /></div>
            <div className="small break">{issue.proposal.proposed_value.slice(0, 400)}</div>
            <button className="btn sm" onClick={() => nav(`/approvals?open=${issue.proposal.id}`)}>Open in Approval Centre</button>
          </div>
        ) : (
          <div className="row"><span className="small muted" style={{ flex: 1 }}>No proposal yet. The AI (or a rule) prepares the exact change; nothing is applied until you approve it.</span>
            {can("manage_seo_data") && <button className="btn primary sm" disabled={busy} onClick={prepare}><Wand2 /> Prepare fix</button>}</div>
        )}
      </Card>
    </Drawer>
  );
}

export default function Audit() {
  const { can } = useApp();
  const nav = useNavigate();
  const latest = useApi("/api/audits/latest");
  const summary = useApi("/api/dashboard?preset=30d");
  const audit = latest.data?.audit;
  const [tab, setTab] = useState("all");
  const [sev, setSev] = useState("");
  const [cat, setCat] = useState("");
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const issuesPath = audit ? `/api/audits/${audit.id}/issues?size=100&page=${page}&severity=${sev}&category=${cat}&q=${encodeURIComponent(q)}` : null;
  const issues = useApi(issuesPath, [issuesPath]);
  const pages = useApi(audit && tab === "pages" ? `/api/audits/${audit.id}/pages?size=500` : null, [tab, audit?.id]);
  const [open, setOpen] = useState(null);
  const [busy, run] = useAction();
  useInterval(() => latest.reload(), 5000, !!latest.data?.running);
  useEffect(() => setPage(1), [sev, cat, q]);

  const scan = () => run(() => api("/api/automation/run", { method: "POST", body: { job: "audit" } }), "Scan queued.").then(latest.reload);
  const exportPdf = () => run(() => api("/api/reports", { method: "POST", body: { kind: "audit" } }), "Complete SEO audit report is being generated — find it in Reports.").then(() => nav("/reports"));

  const cats = latest.data?.category_counts || {};
  const bySev = audit?.summary?.by_severity || {};
  const band = bandOf(audit?.overall_score);
  const overview = issues.data?.overview || [];
  const grouped = useMemo(() => {
    const g = {};
    overview.forEach((o) => { (g[o.category_label] = g[o.category_label] || []).push(o); });
    return g;
  }, [overview]);

  if (latest.loading && !latest.data) return <Loading />;
  if (latest.error) return <ErrorBox error={latest.error} onRetry={latest.reload} />;
  const running = latest.data?.running;
  return (
    <>
      <PageHead title="Site Audit" crumbs={<>oakcraft.in <span>/</span> {audit ? `Audit #${audit.id} · ${fmt.dt(audit.finished_at)}` : "No audit yet"}</>}
        actions={<>{can("run_scans") && <button className="btn primary" disabled={busy || !!running} onClick={scan}><PlayCircle /> {running ? "Scanning…" : "Re-crawl now"}</button>}</>} />
      {running && (
        <div className="card">
          <div className="row"><b>Crawling oakcraft.in</b><span className="muted small">{running.progress?.stage || "starting"} · {running.progress?.crawled || 0} / {running.progress?.max || "?"} URLs</span></div>
          <div className="progress" style={{ marginTop: 10 }}><i style={{ width: `${Math.min(100, ((running.progress?.crawled || 0) / (running.progress?.max || 1)) * 100)}%` }} /></div>
        </div>
      )}
      {!audit ? (
        <Card><div className="empty">No completed audit yet. Click <b>Re-crawl now</b> to crawl oakcraft.in (robots.txt respected, crawl limit from Settings).</div></Card>
      ) : (
        <>
          <div className="grid" style={{ gridTemplateColumns: "minmax(0,1.35fr) minmax(0,1.65fr) minmax(0,1.5fr)", alignItems: "stretch" }}>
            <Card title="Health score">
              <div className="row nowrap" style={{ gap: 18, alignItems: "center" }}>
                <Gauge value={audit.overall_score} size={170} />
                <div className="stack" style={{ gap: 4, flex: 1 }}>
                  {BANDS.map((b) => (
                    <div key={b.label} className={`legend-band ${band?.label === b.label ? "on" : ""}`}>
                      <span className="ld"><i style={{ background: b.color }} />{b.label}</span><span className="mono tiny">{b.min}–{b.max}</span>
                    </div>
                  ))}
                </div>
              </div>
              <div className="tiny faint" style={{ marginTop: 8 }} title={audit.summary?.score_formula}>Technical score {audit.technical_score}/100 · hover for formula</div>
            </Card>
            <div className="grid g2" style={{ gap: 16 }}>
              <div className="card kpi"><div className="kpi-label">Pages crawled</div><div className="kpi-value">{fmt.full(audit.pages_crawled)}</div><div className="kpi-foot">{audit.summary?.truncated ? "crawl limit reached" : "complete crawl"}</div></div>
              <div className="card kpi"><div className="kpi-label">Critical + high</div><div className="kpi-value" style={{ color: "var(--sev-high)" }}>{fmt.full((bySev.critical || 0) + (bySev.high || 0))}</div><div className="kpi-foot">errors</div></div>
              <div className="card kpi"><div className="kpi-label">Medium</div><div className="kpi-value" style={{ color: "var(--sev-medium)" }}>{fmt.full(bySev.medium || 0)}</div><div className="kpi-foot">warnings</div></div>
              <div className="card kpi"><div className="kpi-label">Low</div><div className="kpi-value" style={{ color: "var(--sev-low)" }}>{fmt.full(bySev.low || 0)}</div><div className="kpi-foot">notices</div></div>
            </div>
            <Card title={<span className="row nowrap" style={{ gap: 8 }}><Sparkles size={14} color="var(--accent-2)" /> AI-generated analysis</span>} className="ai-panel"
              right={<button className="btn sm" onClick={() => nav("/assistant?q=" + encodeURIComponent("Find the biggest SEO problems from the latest audit and tell me what to fix first."))}>Ask AI</button>}>
              {summary.data?.ai_daily_summary ? (
                <div className="small">
                  <h4>Overview</h4><div>{summary.data.ai_daily_summary.headline}</div>
                  <h4>Biggest wins</h4>
                  <ul style={{ margin: 0, paddingLeft: 18 }}>{summary.data.ai_daily_summary.bullets.slice(0, 4).map((b, i) => <li key={i}>{b}</li>)}</ul>
                </div>
              ) : <div className="small muted">The daily automation writes an analysis here. Top drivers of the score:
                <ul style={{ paddingLeft: 18 }}>{(audit.summary?.score_drivers || []).slice(0, 4).map((d) => <li key={d.code}>{d.name} — {d.pages} URL(s)</li>)}</ul></div>}
            </Card>
          </div>

          <div className="grid g-3-2">
            <div>
              <div className="nav-label" style={{ padding: "0 0 8px" }}>Issue categories</div>
              <div className="grid g2" style={{ gap: 12 }}>
                {Object.entries(cats).map(([k, v]) => (
                  <div key={k} className={`cat-card ${cat === k ? "on" : ""}`} onClick={() => setCat(cat === k ? "" : k)}>
                    <div className="name">{v.label}</div>
                    <div className="row" style={{ gap: 6 }}>{SEVS.filter((s) => v[s]).map((s) => <span key={s} className={`chip ${s}`}>{v[s]} {s}</span>)}</div>
                  </div>
                ))}
              </div>
            </div>
            <Card title="Audit export">
              <div className="small muted" style={{ marginBottom: 12 }}>Download the full audit in your preferred format.</div>
              <div className="grid g2" style={{ gap: 12 }}>
                <button className="cat-card" style={{ textAlign: "center" }} disabled={busy} onClick={exportPdf}><FileText size={26} color="var(--red)" /><div style={{ fontWeight: 600, marginTop: 6 }}>PDF report</div><div className="tiny muted">Complete SEO audit</div></button>
                <button className="cat-card" style={{ textAlign: "center" }} onClick={() => download(`/api/audits/${audit.id}/issues.csv`, "audit-issues.csv")}><FileSpreadsheet size={26} color="var(--green)" /><div style={{ fontWeight: 600, marginTop: 6 }}>Issues (CSV)</div><div className="tiny muted">Every issue with fix</div></button>
              </div>
            </Card>
          </div>

          <Tabs value={tab} onChange={setTab} tabs={[{ key: "all", label: "All issues", n: issues.data?.total }, { key: "pages", label: "All pages", n: audit.pages_crawled }, { key: "overview", label: "Overview by check" }]} />
          {tab === "all" && (
            <div className="grid" style={{ gridTemplateColumns: "minmax(0,1fr)" }}>
              <div className="row">
                <select className="select" style={{ width: 200 }} value={cat} onChange={(e) => setCat(e.target.value)} aria-label="Category">
                  <option value="">All categories</option>{Object.entries(cats).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
                </select>
                <select className="select" style={{ width: 160 }} value={sev} onChange={(e) => setSev(e.target.value)} aria-label="Severity">
                  <option value="">All severities</option>{SEVS.map((s) => <option key={s} value={s}>{s}</option>)}
                </select>
                <input className="input" style={{ width: 280 }} placeholder="URL or issue contains…" value={q} onChange={(e) => setQ(e.target.value)} />
                <div className="spacer" />
                <button className="btn sm" onClick={() => download(`/api/audits/${audit.id}/issues.csv`, "issues.csv")}><Download /> Export</button>
              </div>
              {issues.error && <ErrorBox error={issues.error} />}
              <div className="table-wrap">
                <table className="t">
                  <thead><tr><th>Severity</th><th>Category</th><th>Issue</th><th>URL</th><th>Approval</th></tr></thead>
                  <tbody>
                    {(issues.data?.items || []).map((i) => (
                      <tr key={i.id} className="clickable" onClick={() => setOpen(i)}>
                        <td><Sev s={i.severity} /></td>
                        <td className="small muted nowrap">{i.category_label}</td>
                        <td><div className="t-title">{i.name}</div><div className="t-sub">{i.solution}</div></td>
                        <td style={{ maxWidth: 380 }}><span className="url">{i.url}</span></td>
                        <td><StateBadge s={i.approval_status === "No proposal yet" ? "" : i.approval_status} label={i.approval_status} /></td>
                      </tr>
                    ))}
                    {issues.data && issues.data.items.length === 0 && <tr><td colSpan={5}><div className="empty">No issues match these filters.</div></td></tr>}
                  </tbody>
                </table>
              </div>
              {issues.data && issues.data.total > 100 && (
                <div className="pager"><button className="btn xs" disabled={page <= 1} onClick={() => setPage(page - 1)}>Prev</button>
                  <span>Page {page} of {Math.ceil(issues.data.total / 100)}</span>
                  <button className="btn xs" disabled={page * 100 >= issues.data.total} onClick={() => setPage(page + 1)}>Next</button></div>
              )}
            </div>
          )}
          {tab === "pages" && (pages.loading ? <Loading /> : (
            <DataTable rows={pages.data?.items || []} pageSize={50} columns={[
              { key: "url", label: "URL", render: (r) => <><Url href={r.url} /><div className="t-sub">{r.title || <i className="faint">no title</i>}</div></> },
              { key: "status", label: "Status", num: true, render: (r) => <span style={{ color: r.status >= 400 || !r.status ? "var(--red)" : undefined }}>{r.status || "ERR"}</span> },
              { key: "type", label: "Type" },
              { key: "words", label: "Words", num: true },
              { key: "inlinks", label: "Inlinks", num: true },
              { key: "depth", label: "Depth", num: true },
              { key: "indexable", label: "Indexable", render: (r) => (r.indexable ? "Yes" : <span style={{ color: "var(--red)" }}>No</span>) },
              { key: "in_sitemap", label: "Sitemap", render: (r) => (r.in_sitemap ? "Yes" : "—") },
              { key: "response_ms", label: "ms", num: true }]} />
          ))}
          {tab === "overview" && (
            <div className="grid g2">
              {Object.entries(grouped).map(([g, rows]) => (
                <Card key={g} title={g}>
                  <table className="t"><tbody>{rows.map((o) => (
                    <tr key={o.code} className="clickable" onClick={() => { setTab("all"); setQ(""); setCat(o.category); setSev(o.severity); }}>
                      <td>{o.name}</td><td><Sev s={o.severity} /></td><td className="num">{o.count} ({o.share}%)</td>
                    </tr>))}</tbody></table>
                </Card>
              ))}
            </div>
          )}
        </>
      )}
      <IssueDrawer issue={open} onClose={() => setOpen(null)} onChanged={issues.reload} />
    </>
  );
}
