import { useState } from "react";
import { MapPin, Plus, RefreshCw, Star, Trash2 } from "lucide-react";
import { api, fmt } from "../api";
import { Card, DataTable, ErrorBox, Field, Loading, Modal, NotConnected, PageHead, StateBadge, Url, useAction, useApi, useApp } from "../ui";

export default function Local() {
  const { can } = useApp();
  const { data, error, loading, reload } = useApi("/api/local");
  const [busy, run] = useAction();
  const [adding, setAdding] = useState(false);
  const [l, setL] = useState({ directory: "", url: "" });
  const [tpl, setTpl] = useState("office chair manufacturer in {city}");
  if (loading && !data) return <Loading />;
  if (error) return <ErrorBox error={error} onRetry={reload} />;
  const g = data.gbp || {};
  const rs = data.review_stats || {};
  return (
    <>
      <PageHead title="Local SEO" sub="Delhi NCR first, then major Indian cities. Business Profile data is used only after an authorised account connection."
        actions={<>
          {can("run_scans") && g.connected && <button className="btn" disabled={busy} onClick={() => run(() => api("/api/local/gbp-sync", { method: "POST" }), "Business Profile synced.").then(reload)}><RefreshCw /> Sync Business Profile</button>}
        </>} />
      <div className="grid g3">
        <Card title="Google Business Profile">
          {g.connected ? (
            <div className="stack" style={{ gap: 6 }}>
              <div className="row"><b>{g.info?.title || "Profile connected"}</b><StateBadge s="connected" /></div>
              <div className="small muted">{(g.info?.phoneNumbers?.primaryPhone) || ""} · {g.info?.websiteUri || ""}</div>
              <div className="small">Categories: {g.info?.categories?.primaryCategory?.displayName || "—"}</div>
              <div className="tiny faint">Synced {fmt.ago(g.synced_at)} · {data.gbp_label}</div>
            </div>
          ) : <NotConnected reason="Connect Google Business Profile (OAuth) to monitor reviews and business information." />}
        </Card>
        <Card title="Reviews">
          {rs.count ? (
            <div className="stack" style={{ gap: 6 }}>
              <div className="row"><Star size={18} color="var(--amber)" /><span className="kpi-value" style={{ fontSize: 26 }}>{rs.average}</span><span className="muted small">from {rs.count} reviews</span></div>
              <div className="small">Unanswered: <b>{rs.unanswered}</b></div>
              <div className="row tiny">{Object.entries(rs.distribution || {}).reverse().map(([k, v]) => <span key={k} className="badge">{k}★ {v}</span>)}</div>
            </div>
          ) : <div className="small muted">No review data (Business Profile not connected or not synced).</div>}
        </Card>
        <Card title="Maps visibility check">
          <div className="stack">
            <Field label="Keyword template" hint="{city} is replaced by each target city"><input className="input" value={tpl} onChange={(e) => setTpl(e.target.value)} /></Field>
            {can("run_scans") && <button className="btn primary" disabled={busy || !data.provider_connected} onClick={() => run(() => api("/api/local/maps-refresh", { method: "POST", body: { template: tpl } }), "Maps visibility refreshed.").then(reload)}><MapPin /> Check Google Maps</button>}
            {!data.provider_connected && <div className="tiny muted">Needs DataForSEO (Maps SERP API).</div>}
          </div>
        </Card>
      </div>
      <div className="grid g3">
        {data.cities.map((c) => (
          <Card key={c.city} title={c.city} right={c.maps?.results ? <span className={`badge ${c.maps.oakcraft_position ? "green" : "red"}`}>Maps: {c.maps.oakcraft_position ? `#${c.maps.oakcraft_position}` : "not in top results"}</span> : <span className="badge">Maps: not checked</span>}>
            <div className="small">Dedicated pages: <b>{c.dedicated_pages}</b> · local keywords: <b>{c.keywords.length}</b> ({c.keywords_with_gsc_data} with GSC data)</div>
            {c.pages.slice(0, 3).map((p) => <div key={p.url} className="tiny"><Url href={p.url} /> {p.dedicated ? "" : <span className="faint">(mentions city)</span>}</div>)}
            {c.maps?.results?.length > 0 && <div className="tiny muted" style={{ marginTop: 6 }}>Top local competitors: {c.maps.results.slice(0, 3).map((r) => `${r.title} (${r.rating ?? "–"}★/${r.reviews ?? 0})`).join(", ")}</div>}
            <ul className="small" style={{ paddingLeft: 18, marginBottom: 0 }}>{c.recommendations.map((r, i) => <li key={i}>{r}</li>)}</ul>
          </Card>
        ))}
      </div>
      <Card title="Business directory monitoring" right={can("manage_seo_data") && <button className="btn sm" onClick={() => setAdding(true)}><Plus /> Add listing</button>}>
        <DataTable rows={data.listings} empty="Add your IndiaMART, JustDial, TradeIndia, Sulekha and other listing URLs to check name and phone consistency." columns={[
          { key: "directory", label: "Directory" }, { key: "url", label: "Listing", render: (r) => <Url href={r.url} /> },
          { key: "consistent", label: "NAP", render: (r) => r.consistent === null ? <span className="badge">unknown</span> : r.consistent ? <span className="badge green">consistent</span> : <span className="badge red">mismatch</span> },
          { key: "mismatches", label: "Notes", render: (r) => <span className="small">{(r.mismatches || []).join(" ")}</span> },
          { key: "last_checked", label: "Checked", render: (r) => fmt.ago(r.last_checked) },
          { key: "x", label: "", sort: false, render: (r) => can("manage_seo_data") && <div className="row nowrap"><button className="btn xs" onClick={() => run(() => api(`/api/local/listings/${r.id}/check`, { method: "POST" })).then(reload)}>Check</button><button className="btn xs ghost" onClick={() => run(() => api(`/api/local/listings/${r.id}`, { method: "DELETE" })).then(reload)}><Trash2 size={12} /></button></div> }]} />
      </Card>
      <Card title="Business information consistency on oakcraft.in">
        <div className="small muted">Approved contact details (Settings → Site): {(data.nap.canonical_nap.phones || []).join(", ")} · {(data.nap.canonical_nap.emails || []).join(", ")}</div>
        <DataTable search={false} rows={data.nap.site_pages_with_unexpected_contact_details} empty="No unexpected phone numbers or emails found on crawled pages." columns={[{ key: "url", label: "Page", render: (r) => <Url href={r.url} /> }, { key: "unexpected_phones", label: "Unexpected phones", render: (r) => r.unexpected_phones.join(", ") }, { key: "unexpected_emails", label: "Unexpected emails", render: (r) => r.unexpected_emails.join(", ") }]} />
      </Card>
      {data.reviews.length > 0 && (
        <Card title="Latest reviews"><DataTable rows={data.reviews} columns={[{ key: "rating", label: "★", num: true }, { key: "comment", label: "Review", render: (r) => <span className="small">{r.comment}</span> }, { key: "author", label: "Author" }, { key: "created", label: "Date", render: (r) => fmt.date(r.created) }, { key: "has_reply", label: "Replied", render: (r) => (r.has_reply ? "Yes" : <span style={{ color: "var(--amber)" }}>No</span>) }]} /></Card>
      )}
      <Modal open={adding} onClose={() => setAdding(false)} title="Add directory listing">
        <div className="stack">
          <Field label="Directory"><input className="input" value={l.directory} onChange={(e) => setL({ ...l, directory: e.target.value })} placeholder="IndiaMART" /></Field>
          <Field label="Listing URL"><input className="input" value={l.url} onChange={(e) => setL({ ...l, url: e.target.value })} /></Field>
          <button className="btn primary" disabled={busy} onClick={() => run(() => api("/api/local/listings", { method: "POST", body: l }), "Listing added.").then(() => { setAdding(false); reload(); })}>Add</button>
        </div>
      </Modal>
    </>
  );
}
