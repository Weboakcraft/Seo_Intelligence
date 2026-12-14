import { useState } from "react";
import { PlayCircle } from "lucide-react";
import { api } from "../api";
import { Sparkline } from "../charts";
import { Card, DataTable, Delta, ErrorBox, Loading, NotConnected, PageHead, Seg, Url, useAction, useApi, useApp } from "../ui";

export default function Rankings() {
  const { can } = useApp();
  const [source, setSource] = useState("dataforseo");
  const [device, setDevice] = useState("desktop");
  const [location, setLocation] = useState("");
  const { data, error, loading, reload } = useApi(`/api/rankings?source=${source}&device=${device}${location ? `&location=${encodeURIComponent(location)}` : ""}`, [source, device, location]);
  const [busy, run] = useAction();
  const b = data?.buckets || {};
  const connected = data?.available_sources?.[source];
  const comps = Array.from(new Set((data?.keywords || []).flatMap((k) => Object.keys(k.competitors || {})))).slice(0, 3);
  return (
    <>
      <PageHead title="Google Rank Tracker" sub="Observed positions come from DataForSEO's licensed Google SERP API (no scraping). Search Console average positions are shown separately — the two are never mixed."
        actions={can("run_scans") && <button className="btn primary" disabled={busy} onClick={() => run(() => api("/api/rankings/track", { method: "POST" }), "Rankings updated.").then(reload)}><PlayCircle /> Track now</button>} />
      <div className="row">
        <Seg options={[{ value: "dataforseo", label: "SERP positions (DataForSEO)" }, { value: "gsc", label: "Search Console avg position" }]} value={source} onChange={(v) => { setSource(v); setLocation(""); }} />
        <Seg options={(data?.devices || ["desktop", "mobile"]).map((d) => ({ value: d, label: d }))} value={device} onChange={setDevice} />
        {data?.locations?.length > 1 && <select className="select" style={{ width: 200 }} value={location || data.location} onChange={(e) => setLocation(e.target.value)}>{data.locations.map((l) => <option key={l}>{l}</option>)}</select>}
      </div>
      <ErrorBox error={error} />
      {loading && !data ? <Loading /> : (
        <>
          {!connected && <NotConnected reason={source === "dataforseo" ? "DataForSEO is not connected, so observed Google positions cannot be tracked." : "Search Console is not connected."} />}
          <div className="grid g5">
            {[["Top 3", b.top3], ["Top 10", b.top10], ["Top 20", b.top20], ["Top 100", b.top100], ["Not ranking", b.not_ranking]].map(([l, v]) => (
              <div key={l} className="card kpi" style={{ minHeight: 100 }}><div className="kpi-label">{l}</div><div className="kpi-value">{v ?? 0}</div><div className="kpi-foot">{data?.tracked} tracked</div></div>
            ))}
          </div>
          <div className="grid g4">
            <Card title={`Improved (${data?.improved?.length || 0})`}>{(data?.improved || []).slice(0, 8).map((x) => <div key={x.keyword} className="small row nowrap"><span className="ellipsis" style={{ flex: 1 }}>{x.keyword}</span><span className="mono delta up">{x.from}→{x.to}</span></div>)}</Card>
            <Card title={`Declined (${data?.declined?.length || 0})`}>{(data?.declined || []).slice(0, 8).map((x) => <div key={x.keyword} className="small row nowrap"><span className="ellipsis" style={{ flex: 1 }}>{x.keyword}</span><span className="mono delta down">{x.from}→{x.to}</span></div>)}</Card>
            <Card title={`New (${data?.new?.length || 0})`}>{(data?.new || []).slice(0, 8).map((k) => <div key={k} className="small">{k}</div>)}</Card>
            <Card title={`Lost (${data?.lost?.length || 0})`}>{(data?.lost || []).slice(0, 8).map((k) => <div key={k} className="small">{k}</div>)}</Card>
          </div>
          <Card title={`${data?.source_label} · ${data?.location} · ${device}`}>
            <DataTable rows={data?.keywords || []} pageSize={50} empty="No tracked keywords. Mark keywords as tracked on the Keywords page." columns={[
              { key: "keyword", label: "Keyword", render: (k) => <span className="t-title">{k.keyword}</span> },
              { key: "position", label: "Position", num: true, render: (k) => k.position ?? <span className="faint">&gt;100</span>, sortValue: (k) => k.position ?? 999 },
              { key: "change_1d", label: "1 day", num: true, render: (k) => <Delta v={k.change_1d} suffix="" /> },
              { key: "change_7d", label: "7 days", num: true, render: (k) => <Delta v={k.change_7d} suffix="" /> },
              { key: "change_30d", label: "30 days", num: true, render: (k) => <Delta v={k.change_30d} suffix="" /> },
              { key: "history", label: "Trend", sort: false, render: (k) => <div style={{ position: "relative", width: 120, height: 30 }}>{k.history?.length > 1 && <Sparkline values={k.history.map((h) => -(h.position ?? 101))} />}</div> },
              ...comps.map((c) => ({ key: c, label: c, num: true, render: (k) => k.competitors?.[c] ?? "—" })),
              { key: "url", label: "Ranking URL", render: (k) => <Url href={k.url} /> },
              { key: "volume", label: "Volume*", num: true, render: (k) => k.volume ?? "—" },
            ]} />
            <div className="tiny faint" style={{ marginTop: 8 }}>Change = positions gained (+) or lost (−). *Volume is a DataForSEO estimate.</div>
          </Card>
        </>
      )}
    </>
  );
}
