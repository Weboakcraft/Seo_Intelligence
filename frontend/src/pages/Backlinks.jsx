import { useState } from "react";
import { Download, Flag, Plus, RefreshCw, Trash2 } from "lucide-react";
import { api, download, fmt } from "../api";
import { ChartBox } from "../charts";
import { Card, DataTable, ErrorBox, Field, Loading, Modal, NotConnected, PageHead, Seg, StateBadge, Tabs, useAction, useApi, useApp } from "../ui";

export default function Backlinks() {
  const { can, theme } = useApp();
  const ov = useApi("/api/backlinks/overview");
  const [status, setStatus] = useState("");
  const [flagged, setFlagged] = useState("");
  const links = useApi(`/api/backlinks/list?status=${status}${flagged ? `&flagged=${flagged}` : ""}`, [status, flagged]);
  const out = useApi("/api/outreach");
  const [tab, setTab] = useState("links");
  const opps = useApi(tab === "opps" ? "/api/backlinks/opportunities" : null, [tab]);
  const [busy, run] = useAction();
  const [disavow, setDisavow] = useState(null);
  const [evidence, setEvidence] = useState("");
  const [o, setO] = useState(null);
  const d = ov.data;
  const s = d?.summary || {};

  return (
    <>
      <PageHead title="Backlink Intelligence" sub="Backlink data from DataForSEO's Backlinks API (third-party estimates). The platform never buys, builds or submits links. Disavow is manual and needs approval plus a separate confirmation."
        actions={<>
          {can("approve_changes") && <button className="btn" onClick={() => download("/api/backlinks/disavow.txt", "oakcraft-disavow.txt")}><Download /> Approved disavow file</button>}
          {can("run_scans") && <button className="btn primary" disabled={busy} onClick={() => run(() => api("/api/backlinks/refresh", { method: "POST" }), "Backlinks refreshed.").then(() => { ov.reload(); links.reload(); })}><RefreshCw /> Refresh</button>}
        </>} />
      {ov.loading && !d ? <Loading /> : !d?.available ? (
        <NotConnected title="No backlink data yet" reason={d?.reason || "Connect DataForSEO (Backlinks API subscription) and refresh."} />
      ) : (
        <>
          <div className="grid g5">
            {[["Backlinks", s.backlinks], ["Referring domains", s.referring_domains], ["Domain rank", s.rank], ["Spam score", s.backlinks_spam_score], ["Flagged links", d.flagged]].map(([l, v]) => (
              <div key={l} className="card kpi" style={{ minHeight: 100 }}><div className="kpi-label">{l}</div><div className="kpi-value">{fmt.n(v)}</div><div className="kpi-foot tag-estimate tiny">estimate · {fmt.date(d.taken_at)}</div></div>
            ))}
          </div>
          <div className="grid g-2-1">
            <Card title="Backlink history">
              <ChartBox theme={theme} height={220} labels={d.history.map((h) => h.day)} datasets={[{ label: "Backlinks", data: d.history.map((h) => h.backlinks) }, { label: "Referring domains", data: d.history.map((h) => h.referring_domains), fill: false }]} />
            </Card>
            <Card title="Anchor text mix">
              <ChartBox theme={theme} type="doughnut" height={220} labels={Object.keys(s.anchor_mix || {})} datasets={[{ label: "Backlinks", data: Object.values(s.anchor_mix || {}) }]} />
            </Card>
          </div>
          <div className="row">{Object.entries(d.status_counts || {}).map(([k, v]) => <span key={k} className="badge">{k}: <b className="mono">{v}</b></span>)}</div>
        </>
      )}
      <Tabs value={tab} onChange={setTab} tabs={[{ key: "links", label: "Backlinks" }, { key: "anchors", label: "Anchors" }, { key: "domains", label: "Referring domains" }, { key: "opps", label: "Link opportunities" }, { key: "outreach", label: "Outreach history" }]} />
      {tab === "links" && (
        <DataTable rows={links.data || []} pageSize={30} toolbar={<>
          <Seg options={[{ value: "", label: "All" }, { value: "new", label: "New" }, { value: "live", label: "Live" }, { value: "lost", label: "Lost" }]} value={status} onChange={setStatus} />
          <Seg options={[{ value: "", label: "Any" }, { value: "true", label: "Suspicious" }]} value={flagged} onChange={setFlagged} /></>}
          columns={[
            { key: "domain", label: "From", render: (b) => <><div className="t-title">{b.domain}</div><a className="url" href={b.source_url} target="_blank" rel="noreferrer noopener">{fmt.short(b.source_url)}</a></> },
            { key: "anchor", label: "Anchor", render: (b) => <><div className="small">{b.anchor || <i className="faint">(empty)</i>}</div><div className="tiny faint">{b.anchor_type}</div></> },
            { key: "target_url", label: "To", render: (b) => <span className="small">{fmt.short(b.target_url)}</span> },
            { key: "dofollow", label: "Follow", render: (b) => (b.dofollow ? "dofollow" : "nofollow") },
            { key: "domain_rank", label: "Rank*", num: true }, { key: "spam_score", label: "Spam*", num: true },
            { key: "status", label: "Status", render: (b) => <StateBadge s={b.status === "lost" ? "failed" : b.status === "new" ? "queued" : "ok"} label={b.status} /> },
            { key: "flag_reasons", label: "Flags", render: (b) => b.flagged ? <div className="tiny" style={{ color: "var(--orange)", maxWidth: 220 }}>{b.flag_reasons.join("; ")}</div> : "—" },
            { key: "x", label: "", sort: false, render: (b) => b.flagged && can("manage_seo_data") && <button className="btn xs danger" onClick={() => { setDisavow(`domain:${b.domain}`); setEvidence(b.flag_reasons.join("; ")); }}><Flag size={12} /> Propose disavow</button> },
          ]} />
      )}
      {tab === "anchors" && <DataTable rows={d?.anchors || []} columns={[{ key: "anchor", label: "Anchor" }, { key: "backlinks", label: "Backlinks", num: true }, { key: "referring_domains", label: "Ref. domains", num: true }]} />}
      {tab === "domains" && <DataTable rows={d?.referring_domains || []} columns={[{ key: "domain", label: "Domain" }, { key: "rank", label: "Rank*", num: true }, { key: "backlinks", label: "Backlinks", num: true }, { key: "spam_score", label: "Spam*", num: true }, { key: "first_seen", label: "First seen", render: (r) => fmt.date(r.first_seen) }]} />}
      {tab === "opps" && (opps.error ? <ErrorBox error={opps.error} /> : opps.loading ? <Loading /> : (
        <Card title="Domains that link to competitors but not to Oakcraft" right={<span className="tiny tag-estimate">{opps.data?.label}</span>}>
          <DataTable rows={opps.data?.rows || []} columns={[{ key: "domain", label: "Domain" }, { key: "rank", label: "Rank*", num: true },
            { key: "links_to", label: "Links to", render: (r) => r.links_to.join(", "), sortValue: (r) => r.links_to.length },
            { key: "x", label: "", sort: false, render: (r) => can("manage_seo_data") && <button className="btn xs" onClick={() => setO({ target_domain: r.domain, contact: "", opportunity_type: "competitor link", status: "planned", notes: `Links to ${r.links_to.join(", ")}` })}><Plus size={12} /> Outreach</button> }]} />
          <div className="small muted" style={{ marginTop: 10 }}>Safe link-building ideas for a Delhi manufacturer: supplier/manufacturer listings (IndiaMART, TradeIndia, JustDial), GeM catalogue, client case studies with corporate clients, industry associations, local business press, and genuinely useful buying guides that others cite. Never buy links.</div>
        </Card>
      ))}
      {tab === "outreach" && (
        <Card title="Outreach history" right={can("manage_seo_data") && <button className="btn sm" onClick={() => setO({ target_domain: "", contact: "", opportunity_type: "", status: "planned", notes: "" })}><Plus /> Add</button>}>
          <DataTable rows={out.data || []} columns={[{ key: "target_domain", label: "Domain" }, { key: "contact", label: "Contact" }, { key: "opportunity_type", label: "Type" },
            { key: "status", label: "Status", render: (r) => <span className="badge">{r.status}</span> }, { key: "notes", label: "Notes", render: (r) => <span className="small">{r.notes}</span> },
            { key: "updated_at", label: "Updated", render: (r) => fmt.date(r.updated_at) },
            { key: "x", label: "", sort: false, render: (r) => can("manage_seo_data") && <div className="row nowrap"><button className="btn xs" onClick={() => setO(r)}>Edit</button><button className="btn xs ghost" onClick={() => run(() => api(`/api/outreach/${r.id}`, { method: "DELETE" })).then(out.reload)}><Trash2 size={12} /></button></div> }]} />
        </Card>
      )}
      <Modal open={!!disavow} onClose={() => setDisavow(null)} title="Propose for disavow">
        <div className="stack">
          <div className="notice warn small">This only creates a proposal in the Approval Centre. Disavowing good links can hurt rankings; the file is uploaded by a person in Search Console — never automatically.</div>
          <Field label="Entry"><input className="input mono" value={disavow || ""} onChange={(e) => setDisavow(e.target.value)} /></Field>
          <Field label="Evidence (required)" hint="Why is this link manipulative or harmful?"><textarea className="textarea" value={evidence} onChange={(e) => setEvidence(e.target.value)} /></Field>
          <button className="btn danger" disabled={busy || evidence.length < 20} onClick={() => run(() => api("/api/backlinks/disavow-proposals", { method: "POST", body: { entry: disavow, evidence } }), "Disavow proposal created — review it in the Approval Centre.").then(() => setDisavow(null))}>Create proposal</button>
        </div>
      </Modal>
      <Modal open={!!o} onClose={() => setO(null)} title="Outreach record">
        {o && (
          <div className="stack">
            {["target_domain", "contact", "opportunity_type"].map((k) => <Field key={k} label={k.replace("_", " ")}><input className="input" value={o[k]} onChange={(e) => setO({ ...o, [k]: e.target.value })} /></Field>)}
            <Field label="Status"><select className="select" value={o.status} onChange={(e) => setO({ ...o, status: e.target.value })}>{["planned", "contacted", "replied", "won", "lost"].map((x) => <option key={x}>{x}</option>)}</select></Field>
            <Field label="Notes"><textarea className="textarea" value={o.notes} onChange={(e) => setO({ ...o, notes: e.target.value })} /></Field>
            <button className="btn primary" disabled={busy || !o.target_domain} onClick={() => run(() => api(o.id ? `/api/outreach/${o.id}` : "/api/outreach", { method: o.id ? "PATCH" : "POST", body: { target_domain: o.target_domain, contact: o.contact, opportunity_type: o.opportunity_type, status: o.status, notes: o.notes } }), "Saved.").then(() => { setO(null); out.reload(); })}>Save</button>
          </div>
        )}
      </Modal>
    </>
  );
}
