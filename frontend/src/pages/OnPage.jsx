import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import DOMPurify from "dompurify";
import { CheckCircle2, Download, Send, Wand2, XCircle } from "lucide-react";
import { api, download, fmt } from "../api";
import { Gauge } from "../charts";
import { Card, DataTable, ErrorBox, Field, PageHead, Toggle, Url, useAction, useApi, useApp } from "../ui";

export default function OnPage() {
  const { can } = useApp();
  const [params] = useSearchParams();
  const [url, setUrl] = useState(params.get("url") || "https://oakcraft.in/");
  const [kw, setKw] = useState("");
  const [a, setA] = useState(null);
  const [busy, run] = useAction();
  const hist = useApi("/api/onpage");
  const [fields, setFields] = useState({ seo_title: true, meta_description: true, h1: false, content: false, schema: false, image_alts: false });
  useEffect(() => { if (params.get("url")) setUrl(params.get("url")); }, [params]);
  const analyse = () => run(() => api("/api/onpage/analyze", { method: "POST", body: { url, keyword: kw } }), "Analysis complete.").then((r) => { setA(r); hist.reload(); });
  const open = (id) => run(() => api(`/api/onpage/${id}`)).then(setA);
  const af = a?.after || {};
  const areas = a ? Array.from(new Set(a.findings.map((f) => f.area))) : [];
  return (
    <>
      <PageHead title="On-Page SEO Optimizer" sub="Analyse any oakcraft.in URL: score, issues, keyword opportunities from Search Console, AI-improved metadata and content, and a full Before vs After. Approval is required before anything changes." />
      <Card>
        <div className="row">
          <Field label="Page URL"><input className="input" style={{ width: 520 }} value={url} onChange={(e) => setUrl(e.target.value)} /></Field>
          <Field label="Target keyword (optional)"><input className="input" style={{ width: 260 }} value={kw} onChange={(e) => setKw(e.target.value)} placeholder="from Search Console if blank" /></Field>
          <button className="btn primary" style={{ alignSelf: "flex-end" }} disabled={busy || !can("use_ai")} onClick={analyse}><Wand2 /> {busy ? "Analysing…" : "Analyse page"}</button>
        </div>
      </Card>
      {a && (
        <>
          <div className="grid g-1-2">
            <Card title="SEO score">
              <div className="row" style={{ justifyContent: "space-around" }}>
                <div style={{ textAlign: "center" }}><Gauge value={a.score_before} size={140} /><div className="small muted">Before</div></div>
                <div style={{ textAlign: "center" }}><Gauge value={a.score_after ?? null} size={140} /><div className="small muted">After (simulated)</div></div>
              </div>
              <div className="tiny faint" style={{ marginTop: 6 }}><Url href={a.url} short={false} /> · {fmt.dt(a.created_at)}</div>
            </Card>
            <Card title="Findings">
              <div className="grid g2" style={{ gap: 10 }}>
                {areas.map((ar) => (
                  <div key={ar}><div className="tiny muted" style={{ marginBottom: 4, textTransform: "uppercase", letterSpacing: ".08em" }}>{ar}</div>
                    {a.findings.filter((f) => f.area === ar).map((f, i) => (
                      <div key={i} className="small row nowrap" style={{ gap: 6, alignItems: "flex-start", marginBottom: 4 }}>
                        {f.ok ? <CheckCircle2 size={14} color="var(--green)" style={{ marginTop: 3 }} /> : <XCircle size={14} color="var(--red)" style={{ marginTop: 3 }} />}
                        <span>{f.check}{f.fix && <div className="tiny muted">{f.fix}</div>}</span>
                      </div>))}
                  </div>))}
              </div>
            </Card>
          </div>
          {af.unavailable ? <div className="notice warn">{af.unavailable}</div> : (
            <>
              <Card title="Before vs After">
                <div className="table-wrap"><table className="t">
                  <thead><tr><th style={{ width: 150 }}>Element</th><th>Before (live)</th><th>After (proposed)</th></tr></thead>
                  <tbody>
                    <tr><td>SEO title</td><td className="break">{a.before.title || <i className="faint">missing</i>}<div className="tiny faint">{(a.before.title || "").length} chars</div></td><td className="break" style={{ color: "var(--green)" }}>{af.seo_title}<div className="tiny faint">{(af.seo_title || "").length} chars</div></td></tr>
                    <tr><td>Meta description</td><td className="break">{a.before.meta_description || <i className="faint">missing</i>}</td><td className="break" style={{ color: "var(--green)" }}>{af.meta_description}</td></tr>
                    <tr><td>H1</td><td>{(a.before.h1 || []).join(" | ") || <i className="faint">missing</i>}</td><td style={{ color: "var(--green)" }}>{af.h1}</td></tr>
                    <tr><td>Headings</td><td className="small">{(a.before.h2 || []).slice(0, 10).map((h, i) => <div key={i}>H2: {h}</div>)}</td>
                      <td className="small">{(af.suggested_headings || []).map((h, i) => <div key={i}>H2: {h.h2}{(h.h3 || []).map((x, j) => <div key={j} style={{ paddingLeft: 12 }} className="muted">H3: {x}</div>)}</div>)}</td></tr>
                    <tr><td>Words</td><td className="num">{a.before.word_count}</td><td className="small muted">+ content additions below</td></tr>
                  </tbody>
                </table></div>
                {af.warnings?.length > 0 && <div className="notice warn small" style={{ marginTop: 10 }}>{af.warnings.join(" ")}</div>}
              </Card>
              <div className="grid g2">
                <Card title="Proposed content additions"><div className="html-preview small" dangerouslySetInnerHTML={{ __html: DOMPurify.sanitize((af.improved_intro_html || "") + (af.content_additions_html || "")) }} /></Card>
                <Card title="Recommendations">
                  <ul className="small">{(af.recommendations || []).map((r, i) => <li key={i}>{r}</li>)}</ul>
                  {(af.keyword_opportunities || []).length > 0 && <><h4 className="small">Keyword opportunities</h4><ul className="small">{af.keyword_opportunities.map((k, i) => <li key={i}><b>{k.query}</b> — {k.action}</li>)}</ul></>}
                  {(af.internal_links || []).length > 0 && <><h4 className="small">Internal links to add</h4><ul className="small">{af.internal_links.map((l, i) => <li key={i}>{l.anchor} → <Url href={l.url} /></li>)}</ul></>}
                </Card>
              </div>
              <Card title="Send to Approval Centre">
                <div className="row">
                  {Object.entries(fields).map(([k, v]) => <label key={k} className="row nowrap small" style={{ gap: 6 }}><Toggle on={v} onChange={(x) => setFields({ ...fields, [k]: x })} /> {k.replace("_", " ")}</label>)}
                  <div className="spacer" />
                  <button className="btn" onClick={() => download(`/api/onpage/${a.id}/download`, "onpage.md")}><Download /> Download</button>
                  {can("manage_seo_data") && <button className="btn primary" disabled={busy || !Object.values(fields).some(Boolean)} onClick={() => run(() => api(`/api/onpage/${a.id}/proposals`, { method: "POST", body: { fields: Object.keys(fields).filter((k) => fields[k]) } }), "Proposals created — approve them in the Approval Centre.")}><Send /> Create proposals</button>}
                </div>
              </Card>
            </>
          )}
          {a.gsc_queries?.length > 0 && (
            <Card title="Search Console queries for this page (last 28 days, verified)">
              <DataTable search={false} pageSize={10} rows={a.gsc_queries} columns={[{ key: "query", label: "Query" }, { key: "clicks", label: "Clicks", num: true }, { key: "impressions", label: "Impr.", num: true }, { key: "position", label: "Pos", num: true }, { key: "ctr", label: "CTR", num: true, render: (r) => fmt.pct(r.ctr * 100) }]} />
            </Card>
          )}
        </>
      )}
      <Card title="Previous analyses">
        <ErrorBox error={hist.error} />
        <DataTable search={false} pageSize={10} rows={hist.data || []} onRowClick={(r) => open(r.id)} columns={[{ key: "url", label: "URL", render: (r) => <span className="url">{r.url}</span> }, { key: "score_before", label: "Before", num: true }, { key: "score_after", label: "After", num: true }, { key: "created_at", label: "Date", render: (r) => fmt.dt(r.created_at) }, { key: "created_by", label: "By" }]} />
      </Card>
    </>
  );
}
