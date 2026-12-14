import { useMemo, useState } from "react";
import { Plus, RefreshCw, Sparkles, X } from "lucide-react";
import { api, fmt } from "../api";
import { ChartBox } from "../charts";
import { Card, DataTable, ErrorBox, Loading, NotConnected, PageHead, Tabs, Url, useAction, useApi, useApp } from "../ui";

const OVERLAP = [["shared", "Shared"], ["missing", "Missing"], ["weak", "Weak"], ["strong", "Strong"], ["untapped", "Untapped"], ["unique", "Unique"]];

export default function Competitors() {
  const { can, theme } = useApp();
  const list = useApi("/api/competitors");
  const [sel, setSel] = useState([]);
  const ids = sel.length ? sel : (list.data?.items || []).slice(0, 3).map((c) => c.id);
  const cmp = useApi(list.data ? `/api/competitors/compare?ids=${ids.join(",")}` : null, [ids.join(",")]);
  const gaps = useApi("/api/competitors/gaps");
  const [domain, setDomain] = useState("");
  const [tab, setTab] = useState("untapped");
  const [ai, setAi] = useState(null);
  const [busy, run] = useAction();
  const comps = list.data?.items || [];
  const add = (d, name = "") => run(() => api("/api/competitors", { method: "POST", body: { domain: d, name } }), "Competitor added (research only).").then(() => { setDomain(""); list.reload(); });
  const overlapRows = useMemo(() => (cmp.data?.overlap?.rows || []).filter((r) => r.tags.includes(tab)), [cmp.data, tab]);
  const doms = cmp.data?.overlap?.domains || [];

  if (list.loading && !list.data) return <Loading />;
  return (
    <>
      <PageHead title="Competitor Intelligence" sub="Research only — competitor domains are never managed. Every competitor figure is a DataForSEO estimate, never Google Analytics data."
        actions={can("use_ai") && <button className="btn purple" disabled={busy} onClick={() => run(() => api(`/api/competitors/strategy?ids=${ids.join(",")}`, { method: "POST" })).then(setAi)}><Sparkles /> AI strategy</button>} />
      {!list.data?.provider_connected && <NotConnected reason="DataForSEO is not connected — competitor metrics, keyword overlap and gaps need it." />}
      <Card title="Domains">
        <div className="row">
          <span className="badge brand" style={{ padding: "6px 12px" }}>oakcraft.in (you)</span>
          {comps.map((c) => (
            <span key={c.id} className={`badge ${ids.includes(c.id) ? "teal" : ""}`} style={{ padding: "6px 10px", cursor: "pointer" }} onClick={() => setSel((s) => (s.includes(c.id) ? s.filter((x) => x !== c.id) : [...s, c.id].slice(-3)))}>
              {c.domain} {c.updated_at ? <span className="tiny faint">· {fmt.ago(c.updated_at)}</span> : <span className="tiny faint">· not refreshed</span>}
              {can("run_scans") && <RefreshCw size={12} onClick={(e) => { e.stopPropagation(); run(() => api(`/api/competitors/${c.id}/refresh`, { method: "POST" }), `${c.domain} refreshed.`).then(() => { list.reload(); cmp.reload(); gaps.reload(); }); }} />}
              {can("manage_seo_data") && <X size={12} onClick={(e) => { e.stopPropagation(); window.confirm(`Remove ${c.domain}?`) && run(() => api(`/api/competitors/${c.id}`, { method: "DELETE" })).then(list.reload); }} />}
            </span>
          ))}
          {can("manage_seo_data") && <><input className="input" style={{ width: 220 }} placeholder="competitor.com" value={domain} onChange={(e) => setDomain(e.target.value)} />
            <button className="btn sm" disabled={!domain || busy} onClick={() => add(domain)}><Plus /> Add</button></>}
        </div>
        {comps.length === 0 && (list.data?.suggested || []).length > 0 && (
          <div className="row" style={{ marginTop: 12 }}><span className="small muted">Suggested from your earlier SEO-agent notes:</span>
            {list.data.suggested.map((s) => <button key={s.domain} className="btn xs" onClick={() => add(s.domain, s.name)}>+ {s.name}</button>)}</div>
        )}
        <div className="tiny faint" style={{ marginTop: 8 }}>Click a domain to choose up to 3 for comparison.</div>
      </Card>
      <ErrorBox error={cmp.error} />
      {cmp.data && (
        <Card title="Oakcraft vs competitors" right={<span className="tiny tag-estimate">{cmp.data.label}</span>}>
          <div className="table-wrap">
            <table className="t">
              <thead><tr><th>Metric</th>{cmp.data.columns.map((c) => <th key={c.domain} className="num">{c.is_own ? "★ " : ""}{c.domain}</th>)}</tr></thead>
              <tbody>
                {[["Organic keywords", (c) => c.overview?.organic_keywords], ["Estimated traffic", (c) => c.overview?.estimated_traffic], ["Top 3 keywords", (c) => c.overview?.top3],
                  ["Top 10 keywords", (c) => c.overview?.top10], ["Top 100 keywords", (c) => c.overview?.top100], ["Backlinks", (c) => c.backlinks?.backlinks], ["Referring domains", (c) => c.backlinks?.referring_domains],
                  ["Domain rank", (c) => c.backlinks?.rank]].map(([l, f]) => (
                  <tr key={l}><td>{l}</td>{cmp.data.columns.map((c) => <td key={c.domain} className="num">{fmt.n(f(c))}</td>)}</tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}
      {cmp.data?.overlap && (
        <div className="grid g-1-2">
          <Card title="Keyword overlap">
            <ChartBox theme={theme} type="doughnut" height={240} labels={doms} datasets={[{ label: "Share of keyword universe", data: doms.map((d) => cmp.data.overlap.share_of_union[d]) }]} />
            <div className="small muted" style={{ marginTop: 8 }}>Share of all keywords any of these domains rank for (estimate).</div>
          </Card>
          <Card title="Top opportunities — competitors rank, Oakcraft does not">
            <DataTable search={false} pageSize={10} rows={cmp.data.overlap.top_opportunities} columns={[
              { key: "keyword", label: "Keyword" }, { key: "volume", label: "Volume*", num: true, render: (r) => fmt.full(r.volume) },
              ...doms.slice(1).map((d) => ({ key: d, label: d, num: true, render: (r) => r.positions[d] ?? "—" }))]} />
          </Card>
        </div>
      )}
      {cmp.data?.overlap && (
        <Card title="All keyword details">
          <Tabs value={tab} onChange={setTab} tabs={OVERLAP.map(([k, l]) => ({ key: k, label: l, n: cmp.data.overlap.counts[k] }))} />
          <div style={{ marginTop: 12 }}>
            <DataTable rows={overlapRows} pageSize={25} columns={[{ key: "keyword", label: "Keyword" },
              ...doms.map((d) => ({ key: d, label: d === doms[0] ? `${d} (you)` : d, num: true, render: (r) => r.positions[d] ?? "—", sortValue: (r) => r.positions[d] ?? 999 })),
              { key: "volume", label: "Volume*", num: true, render: (r) => fmt.full(r.volume) }]} />
          </div>
        </Card>
      )}
      <Card title="Keyword gaps" right={<span className="tiny tag-estimate">DataForSEO estimates</span>}>
        <DataTable rows={gaps.data?.items || []} pageSize={20} empty="Refresh a competitor to find keywords it ranks for (top 20) where Oakcraft is not in the top 100." columns={[
          { key: "keyword", label: "Keyword" }, { key: "competitor", label: "Competitor" }, { key: "position", label: "Their pos.", num: true },
          { key: "url", label: "Their page", render: (r) => <Url href={r.url} /> }, { key: "volume", label: "Volume*", num: true, render: (r) => fmt.full(r.volume) },
          { key: "difficulty", label: "KD*", num: true, render: (r) => (r.difficulty == null ? "—" : Math.round(r.difficulty)) },
          { key: "x", label: "", sort: false, render: (r) => r.in_keyword_list ? <span className="tiny muted">in list</span> : can("manage_seo_data") && <button className="btn xs" onClick={() => run(() => api(`/api/competitors/gaps/${r.id}/add`, { method: "POST" }), "Added and tracked.").then(gaps.reload)}>Track</button> }]} />
      </Card>
      {ai && (
        <Card title="AI competitor strategy" className="ai-panel" right={<span className="tiny tag-ai">{ai.label}</span>}>
          <div className="grid g2">
            <div><h4>Competitor strategies</h4>{(ai.competitor_strategies || []).map((c) => <p key={c.domain} className="small"><b>{c.domain}:</b> {c.summary}</p>)}</div>
            <div><h4>Content gaps</h4>{(ai.content_gaps || []).map((g, i) => <p key={i} className="small"><b>{g.topic}</b> ({g.page_type}) — {g.why}<br /><span className="faint">{(g.keywords || []).join(", ")}</span></p>)}</div>
          </div>
          <h4>Actions</h4><ol className="small">{(ai.actions || []).map((a, i) => <li key={i}><b>[{a.priority}]</b> {a.action} <span className="faint">({a.basis})</span></li>)}</ol>
        </Card>
      )}
    </>
  );
}
