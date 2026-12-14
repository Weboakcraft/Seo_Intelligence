import { useState } from "react";
import { RefreshCw } from "lucide-react";
import { api, fmt } from "../api";
import { ChartBox } from "../charts";
import { Basis, Card, DataTable, Delta, ErrorBox, Loading, NotConnected, PageHead, Url, useAction, useApi, useApp } from "../ui";
import { DateFilter, rangeQuery } from "./Dashboard";

function Cmp({ label, cur, prev, ch, f = (v) => fmt.full(v), lower }) {
  return (
    <div className="card kpi" style={{ minHeight: 110 }}>
      <div className="kpi-label">{label}</div>
      <div className="kpi-value">{f(cur)}</div>
      <div className="row nowrap"><Delta v={ch} lowerBetter={lower} /><span className="tiny muted">vs {f(prev)}</span></div>
    </div>
  );
}

export default function Analytics() {
  const { can, theme } = useApp();
  const [range, setRange] = useState({ preset: "30d" });
  const { data, error, loading, reload } = useApi(`/api/analytics?${rangeQuery(range)}`, [range.preset, range.start, range.end]);
  const [busy, run] = useAction();
  const g = data?.gsc;
  const a = data?.ga4;
  return (
    <>
      <PageHead title="Search Console & Analytics" sub="Verified first-party Google data. Comparisons use the previous period of equal length."
        actions={<><DateFilter value={range} onChange={setRange} />{can("run_scans") && <button className="btn" disabled={busy} onClick={() => run(() => api("/api/analytics/sync?full=true", { method: "POST" }), "Synced 16 months of history.").then(reload)}><RefreshCw /> Full sync</button>}</>} />
      <ErrorBox error={error} onRetry={reload} />
      {loading && !data ? <Loading /> : data && (
        <>
          <div className="tiny faint">{data.range.start} – {data.range.end} vs {data.range.prev_start} – {data.range.prev_end}. {data.range.note}</div>
          <h3 className="muted">Google Search Console</h3>
          {!data.connected.gsc ? <NotConnected reason="Connect Search Console to see clicks, impressions, CTR, position, queries, pages, devices and countries." /> : data.gsc_error ? <div className="notice danger">{data.gsc_error}</div> : g && (
            <>
              <div className="grid g4">
                <Cmp label="Clicks" cur={g.current.clicks} prev={g.previous.clicks} ch={g.change_pct.clicks} />
                <Cmp label="Impressions" cur={g.current.impressions} prev={g.previous.impressions} ch={g.change_pct.impressions} />
                <Cmp label="CTR" cur={g.current.ctr} prev={g.previous.ctr} ch={g.change_pct.ctr} f={(v) => fmt.pct(v * 100, 2)} />
                <Cmp label="Average position" cur={g.current.position} prev={g.previous.position} ch={g.change_pct.position} f={(v) => v?.toFixed(1)} lower />
              </div>
              <Card title="What explains the change" className="ai-panel">
                {(data.findings || []).map((f, i) => <div key={i} className="small" style={{ marginBottom: 6 }}><Basis b={f.basis} /> {f.text}</div>)}
              </Card>
              <div className="grid g2">
                <Card title="Clicks & impressions"><ChartBox theme={theme} height={240} labels={(data.series?.clicks || []).map((p) => p.period)} options={{ y2: { beginAtZero: true } }} datasets={[{ label: "Clicks", data: (data.series?.clicks || []).map((p) => p.value) }, { label: "Impressions", data: (data.series?.impressions || []).map((p) => p.value), yAxisID: "y2", fill: false }]} /></Card>
                <Card title="Average position"><ChartBox theme={theme} height={240} fill={false} options={{ y: { reverse: true } }} labels={(data.series?.position || []).map((p) => p.period)} datasets={[{ label: "Position", data: (data.series?.position || []).map((p) => p.value) }]} /></Card>
              </div>
              <div className="grid g2">
                <Card title="Top queries"><DataTable pageSize={12} rows={data.queries || []} columns={[{ key: "query", label: "Query" }, { key: "clicks", label: "Clicks", num: true }, { key: "impressions", label: "Impr.", num: true }, { key: "ctr", label: "CTR", num: true, render: (r) => fmt.pct(r.ctr * 100) }, { key: "position", label: "Pos", num: true, render: (r) => r.position.toFixed(1) }]} /></Card>
                <Card title="Pages"><DataTable pageSize={12} rows={data.pages?.top || []} columns={[{ key: "page", label: "Page", render: (r) => <Url href={r.page} /> }, { key: "clicks", label: "Clicks", num: true }, { key: "impressions", label: "Impr.", num: true }, { key: "position", label: "Pos", num: true, render: (r) => r.position.toFixed(1) }]} /></Card>
                <Card title="Devices"><ChartBox theme={theme} type="doughnut" height={220} labels={(data.devices || []).map((d) => d.device)} datasets={[{ label: "Clicks", data: (data.devices || []).map((d) => d.clicks) }]} /></Card>
                <Card title="Countries"><ChartBox theme={theme} type="bar" horizontal legend={false} height={220} labels={(data.countries || []).slice(0, 10).map((d) => d.country.toUpperCase())} datasets={[{ label: "Clicks", data: (data.countries || []).slice(0, 10).map((d) => d.clicks) }]} /></Card>
              </div>
            </>
          )}
          <h3 className="muted">Google Analytics 4 — Organic Search</h3>
          {!data.connected.ga4 ? <NotConnected reason="Connect GA4 to see organic sessions, users, engagement, conversions (key events), lead events and revenue." /> : data.ga4_error ? <div className="notice danger">{data.ga4_error}</div> : a && (
            <>
              <div className="grid g5">
                <Cmp label="Organic sessions" cur={a.current.sessions} prev={a.previous.sessions} ch={a.change_pct.sessions} />
                <Cmp label="Active users" cur={a.current.users} prev={a.previous.users} ch={a.change_pct.users} />
                <Cmp label="Conversions (key events)" cur={a.current.key_events} prev={a.previous.key_events} ch={a.change_pct.key_events} />
                <Cmp label="Lead events" cur={a.current.leads} prev={a.previous.leads} ch={a.change_pct.leads} />
                <Cmp label="Organic revenue ₹" cur={a.current.revenue} prev={a.previous.revenue} ch={a.change_pct.revenue} />
              </div>
              <div className="small muted">Engagement rate {fmt.pct((a.current.engagement_rate || 0) * 100)} · avg session {Math.round(a.current.avg_session_s || 0)}s · lead events tracked: {(a.current.lead_events_configured || []).join(", ") || "none configured"} {Object.keys(a.current.lead_breakdown || {}).length > 0 && `· ${Object.entries(a.current.lead_breakdown).map(([k, v]) => `${k}: ${v}`).join(", ")}`}</div>
              <div className="grid g2">
                <Card title="Organic landing pages"><DataTable pageSize={12} rows={data.landing_pages || []} columns={[{ key: "landingPagePlusQueryString", label: "Landing page" }, { key: "sessions", label: "Sessions", num: true }, { key: "engagementRate", label: "Engaged", num: true, render: (r) => fmt.pct(r.engagementRate * 100) }, { key: "keyEvents", label: "Conv.", num: true }, { key: "totalRevenue", label: "Revenue ₹", num: true }]} /></Card>
                <Card title="All traffic sources"><DataTable pageSize={12} rows={data.source_medium || []} columns={[{ key: "sessionSourceMedium", label: "Source / medium" }, { key: "sessions", label: "Sessions", num: true }, { key: "keyEvents", label: "Conv.", num: true }]} /></Card>
              </div>
            </>
          )}
        </>
      )}
    </>
  );
}
