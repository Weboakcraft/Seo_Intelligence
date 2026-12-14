import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Database, Plus, Sparkles, Trash2 } from "lucide-react";
import { api, fmt } from "../api";
import { Card, DataTable, ErrorBox, Field, Loading, Modal, PageHead, ScoreBar, Toggle, Url, useAction, useApi, useApp } from "../ui";

const FLAGS = [["commercial", "Commercial"], ["transactional", "Transactional"], ["informational", "Informational"], ["long_tail", "Long-tail"],
  ["local", "Local"], ["product", "Product"], ["buyer_intent", "Buyer intent"], ["competitor", "Competitor"], ["low_competition", "Low competition"]];

export default function Keywords() {
  const { can } = useApp();
  const [params] = useSearchParams();
  const [flag, setFlag] = useState("");
  const [tracked, setTracked] = useState("");
  const q = params.get("q") || "";
  const { data, error, loading, reload, setData } = useApi(`/api/keywords?flag=${flag}&q=${encodeURIComponent(q)}${tracked ? `&tracked=${tracked}` : ""}`, [flag, q, tracked]);
  const [busy, run] = useAction();
  const [adding, setAdding] = useState(false);
  const [discover, setDiscover] = useState(false);
  const [kw, setKw] = useState({ keyword: "", topic: "", tracked: true, target_url: "" });
  const [seeds, setSeeds] = useState("");

  const patch = (k, body) => run(() => api(`/api/keywords/${k.id}`, { method: "PATCH", body })).then((r) => setData((d) => ({ ...d, items: d.items.map((x) => (x.id === r.id ? r : x)) })));
  const del = (k) => window.confirm(`Delete '${k.keyword}'?`) && run(() => api(`/api/keywords/${k.id}`, { method: "DELETE" }), "Deleted.").then(reload);
  const src = data?.sources || {};

  return (
    <>
      <PageHead title="Keyword Research" sub="AI suggests ideas; search volume, difficulty and CPC come only from a connected data provider and are labelled as estimates. Positions come from Search Console."
        actions={can("manage_seo_data") && <>
          <button className="btn" onClick={() => setAdding(true)}><Plus /> Add keyword</button>
          {src.gsc && <button className="btn" disabled={busy} onClick={() => run(() => api("/api/keywords/import-gsc", { method: "POST" }), "Imported real queries from Search Console.").then(reload)}><Database /> Import GSC queries</button>}
          {src.dataforseo && <button className="btn" disabled={busy} onClick={() => run(() => api("/api/keywords/enrich", { method: "POST" }), "Metrics refreshed.").then(reload)}>Refresh metrics</button>}
          <button className="btn primary" onClick={() => setDiscover(true)}><Sparkles /> Discover keywords</button>
        </>} />
      <div className="row">
        <span className={`badge ${src.dataforseo ? "green" : ""}`}>Volume/KD: {src.dataforseo ? "DataForSEO connected" : "provider not connected — shown as not available"}</span>
        <span className={`badge ${src.gsc ? "green" : ""}`}>Positions: {src.gsc ? "Search Console connected" : "Search Console not connected"}</span>
        <span className={`badge ${src.claude ? "green" : ""}`}>Ideas: {src.claude ? "Claude connected" : "Claude not connected"}</span>
      </div>
      <div className="row">
        <button className={`btn sm ${flag === "" ? "primary" : ""}`} onClick={() => setFlag("")}>All</button>
        {FLAGS.map(([k, l]) => <button key={k} className={`btn sm ${flag === k ? "primary" : ""}`} onClick={() => setFlag(k)}>{l} <span className="mono tiny">{data?.flag_counts?.[k] || 0}</span></button>)}
        <div className="spacer" />
        <select className="select" style={{ width: 150 }} value={tracked} onChange={(e) => setTracked(e.target.value)} aria-label="Tracked"><option value="">All keywords</option><option value="true">Tracked only</option><option value="false">Not tracked</option></select>
      </div>
      <ErrorBox error={error} onRetry={reload} />
      {loading && !data ? <Loading /> : (
        <Card className="pad0" style={{ padding: 14 }}>
          <DataTable rows={data?.items || []} pageSize={50} empty="No keywords yet — click Discover keywords or Add keyword." columns={[
            { key: "keyword", label: "Keyword", render: (k) => <><div className="t-title">{k.keyword}</div><div className="t-sub">{k.flags.map((f) => f.replace("_", " ")).join(" · ")}</div></> },
            { key: "search_volume", label: "Volume", num: true, render: (k) => k.search_volume === null ? <span className="faint small" title="Not available from a connected provider">n/a</span> : <span title={k.metrics_source}>{fmt.full(k.search_volume)}<span className="tag-estimate tiny"> est</span></span> },
            { key: "keyword_difficulty", label: "KD", num: true, render: (k) => k.keyword_difficulty === null ? <span className="faint small">n/a</span> : <span>{Math.round(k.keyword_difficulty)}<span className="tag-estimate tiny"> est</span></span> },
            { key: "intent", label: "Intent", render: (k) => k.intent ? <span className="badge" title={k.intent_source}>{k.intent}</span> : <span className="faint small">—</span> },
            { key: "cpc", label: "CPC ₹", num: true, render: (k) => (k.cpc === null ? "—" : k.cpc.toFixed(2)) },
            { key: "competition", label: "Comp.", render: (k) => k.competition || "—" },
            { key: "gsc_position", label: "Position", num: true, render: (k) => k.gsc_position ?? (k.serp_position ? `${k.serp_position} (SERP)` : "—") },
            { key: "target_url", label: "Target URL", render: (k) => <><Url href={k.target_url} />{k.target_url_source && <div className="tiny faint">{k.target_url_source}</div>}</> },
            { key: "opportunity_score", label: "Opportunity", render: (k) => <ScoreBar v={k.opportunity_score} partial={k.opportunity_partial} />, sortValue: (k) => k.opportunity_score ?? -1 },
            { key: "suggested_content", label: "Suggested content", render: (k) => <div className="small" style={{ maxWidth: 260 }}><b>{k.suggested_content}</b><div className="tiny muted">{k.recommended_action}</div></div> },
            { key: "priority", label: "Priority", render: (k) => <span className={`badge ${k.priority === "High" ? "red" : k.priority === "Medium" ? "amber" : ""}`}>{k.priority}</span> },
            { key: "is_tracked", label: "Track", render: (k) => <Toggle on={k.is_tracked} disabled={!can("manage_seo_data")} onChange={(v) => patch(k, { is_tracked: v })} /> },
            { key: "x", label: "", sort: false, render: (k) => can("manage_seo_data") && <button className="btn xs ghost" onClick={() => del(k)} aria-label="Delete"><Trash2 size={14} /></button> },
          ]} />
          <div className="tiny faint" style={{ padding: "8px 4px 0" }}>{data?.labels?.volume}. {data?.labels?.difficulty}. Position: {data?.labels?.position}. Opportunity = volume, difficulty, intent and current position; “partial” means inputs are missing.</div>
        </Card>
      )}
      <Modal open={adding} onClose={() => setAdding(false)} title="Add keyword">
        <div className="stack">
          <Field label="Keyword"><input className="input" value={kw.keyword} onChange={(e) => setKw({ ...kw, keyword: e.target.value })} placeholder="office chair manufacturer in delhi" /></Field>
          <Field label="Topic / cluster"><input className="input" value={kw.topic} onChange={(e) => setKw({ ...kw, topic: e.target.value })} /></Field>
          <Field label="Target URL (optional, oakcraft.in)"><input className="input" value={kw.target_url} onChange={(e) => setKw({ ...kw, target_url: e.target.value })} /></Field>
          <div className="row"><Toggle on={kw.tracked} onChange={(v) => setKw({ ...kw, tracked: v })} /> <span className="small">Track daily rankings</span></div>
          <button className="btn primary" disabled={busy || !kw.keyword} onClick={() => run(() => api("/api/keywords", { method: "POST", body: kw }), "Keyword added.").then(() => { setAdding(false); setKw({ keyword: "", topic: "", tracked: true, target_url: "" }); reload(); })}>Add</button>
        </div>
      </Modal>
      <Modal open={discover} onClose={() => setDiscover(false)} title="Discover keywords" wide>
        <div className="stack">
          <div className="small muted">Leave empty to use the default topics from Settings (office chair manufacturer, office furniture manufacturer, recliner, sofa, wooden table, workstation, institutional furniture, furniture manufacturer in Delhi / India).</div>
          <Field label="Seed topics (one per line)"><textarea className="textarea" rows={6} value={seeds} onChange={(e) => setSeeds(e.target.value)} /></Field>
          <div className="small">Sources: {src.claude ? "Claude ideas ✔" : "Claude ✖"} · {src.dataforseo ? "DataForSEO suggestions + metrics ✔" : "DataForSEO ✖ (no volumes)"} · local city templates ✔</div>
          <button className="btn primary" disabled={busy} onClick={() => run(() => api("/api/keywords/discover", { method: "POST", body: { seeds: seeds.split("\n").map((s) => s.trim()).filter(Boolean) } }), "Discovery finished.").then(() => { setDiscover(false); reload(); })}>{busy ? "Researching…" : "Run discovery"}</button>
        </div>
      </Modal>
    </>
  );
}
