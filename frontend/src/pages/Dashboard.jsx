import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { Bot, CalendarClock, ClipboardCheck, PlayCircle, RefreshCw } from "lucide-react";
import { api, fmt } from "../api";
import { BANDS, ChartBox, Gauge, Sparkline, bandOf } from "../charts";
import { Basis, Card, DataTable, Delta, ErrorBox, Loading, NotConnected, PageHead, Seg, StateBadge, Url, useAction, useApi, useApp } from "../ui";

export const PRESETS = [
  { value: "today", label: "Today" }, { value: "yesterday", label: "Yesterday" }, { value: "7d", label: "7D" },
  { value: "30d", label: "30D" }, { value: "90d", label: "90D" }, { value: "6m", label: "6M" }, { value: "12m", label: "12M" },
  { value: "custom", label: "Custom" },
];

export function DateFilter({ value, onChange }) {
  const [s, setS] = useState(value.start || "");
  const [e, setE] = useState(value.end || "");
  return (
    <div className="row">
      <Seg options={PRESETS} value={value.preset} onChange={(p) => onChange(p === "custom" ? { preset: p, start: s, end: e } : { preset: p })} />
      {value.preset === "custom" && (
        <>
          <input className="input" type="date" style={{ width: 150 }} value={s} onChange={(x) => setS(x.target.value)} aria-label="Start date" />
          <input className="input" type="date" style={{ width: 150 }} value={e} onChange={(x) => setE(x.target.value)} aria-label="End date" />
          <button className="btn sm" disabled={!s || !e} onClick={() => onChange({ preset: "custom", start: s, end: e })}>Apply</button>
        </>
      )}
    </div>
  );
}

export const rangeQuery = (r) => `preset=${r.preset}${r.preset === "custom" ? `&start=${r.start}&end=${r.end}` : ""}`;

function Kpi({ c, spark }) {
  const value = !c.available ? "—" : c.format === "percent" ? `${c.value}%` : c.format === "decimal" ? c.value : fmt.n(c.value);
  return (
    <div className="card kpi">
      <div className="kpi-label">{c.label}</div>
      <div className={`kpi-value ${c.available ? "" : "na"}`}>{value}</div>
      {c.available ? (
        <div className="row nowrap" style={{ gap: 8 }}>
          <Delta v={c.change_pct} lowerBetter={c.key === "position" || c.key === "tech_errors"} />
          {c.previous !== null && c.previous !== undefined && <span className="tiny muted">vs {c.format === "percent" ? `${c.previous}%` : fmt.n(c.previous)}</span>}
        </div>
      ) : (
        <div className="tiny muted" style={{ maxWidth: "90%" }}>{c.reason}</div>
      )}
      <div className="kpi-foot">{c.available ? <Basis b={c.basis} source={c.source} /> : <span className="src"><b>Unavailable</b> · {c.source}</span>}</div>
      {c.available && spark && <Sparkline values={spark} />}
    </div>
  );
}

function HealthKpi({ c }) {
  const b = bandOf(c.value);
  return (
    <div className="card kpi" style={{ alignItems: "center", justifyContent: "center" }}>
      <div className="kpi-label" style={{ alignSelf: "flex-start" }}>{c.label}</div>
      {c.available ? (
        <>
          <Gauge value={c.value} size={118} thickness={11} />
          <span className="badge" style={{ color: b?.color, background: "var(--card-3)", marginTop: -8 }}>{b?.label}</span>
        </>
      ) : <div className="tiny muted">{c.reason}</div>}
      <div className="kpi-foot" style={{ alignSelf: "stretch" }}><Basis b="computed" source={c.source} /></div>
    </div>
  );
}

export default function Dashboard() {
  const { can, theme } = useApp();
  const nav = useNavigate();
  const [range, setRange] = useState({ preset: "30d" });
  const [grain, setGrain] = useState("day");
  const { data, error, loading, reload } = useApi(`/api/dashboard?${rangeQuery(range)}`, [range.preset, range.start, range.end]);
  const [busy, run] = useAction();
  const scan = () => run(() => api("/api/automation/run", { method: "POST", body: { job: "audit" } }), "Site scan queued — see Automation for progress.").then(() => nav("/automation"));

  if (loading && !data) return <Loading label="Loading dashboard…" />;
  if (error) return <ErrorBox error={error} onRetry={reload} />;
  const cards = Object.fromEntries(data.cards.map((c) => [c.key, c]));
  const ch = data.charts || {};
  const traffic = ch.traffic?.[grain] || [];
  const impr = grain === "day" ? ch.impressions?.day : ch.impressions?.month;
  const sched = data.schedule || {};
  return (
    <>
      <PageHead
        title="Dashboard"
        sub={<>oakcraft.in · {fmt.date(data.range.start)} – {fmt.date(data.range.end)} <span className="faint">· {data.range.note}</span></>}
        actions={<>
          <DateFilter value={range} onChange={setRange} />
          <button className="btn" onClick={reload} aria-label="Refresh"><RefreshCw /></button>
          {can("run_scans") && <button className="btn primary" disabled={busy} onClick={scan}><PlayCircle /> Scan now</button>}
        </>}
      />

      <div className="grid g4">
        {data.cards.map((c) => c.key === "health" ? <HealthKpi key={c.key} c={c} /> :
          <Kpi key={c.key} c={c} spark={c.key === "clicks" ? ch.traffic?.day?.map((p) => p.value) : c.key === "impressions" ? ch.impressions?.day?.map((p) => p.value) : null} />)}
      </div>

      <div className="grid g-2-1">
        <Card title="SEO performance overview" right={<Seg options={[{ value: "day", label: "Daily" }, { value: "week", label: "Weekly" }, { value: "month", label: "Monthly" }]} value={grain} onChange={setGrain} />}>
          {ch.traffic ? (
            <>
              <ChartBox theme={theme} height={280} labels={traffic.map((p) => p.period)} options={{ y2: { beginAtZero: true } }}
                datasets={[{ label: "Organic clicks", data: traffic.map((p) => p.value) },
                  ...(impr && grain !== "week" ? [{ label: "Impressions", data: impr.map((p) => p.value), yAxisID: "y2", fill: false }] : [])]} />
              <div className="tiny faint" style={{ marginTop: 8 }}><Basis b="verified" source="Google Search Console" /></div>
            </>
          ) : <NotConnected reason={cards.clicks?.reason || "Connect Google Search Console to see organic traffic."} />}
        </Card>
        <Card title="Top keywords" right={<Link to="/keywords" className="small">All keywords</Link>}>
          {data.top_keywords.length ? (
            <div className="table-wrap borderless">
              <table className="t">
                <thead><tr><th>Keyword</th><th className="num">GSC pos</th><th className="num">Clicks</th><th className="num">Volume*</th></tr></thead>
                <tbody>{data.top_keywords.map((k) => (
                  <tr key={k.keyword}><td className="t-title">{k.keyword}</td><td className="num">{k.gsc_position ?? "—"}</td><td className="num">{fmt.n(k.clicks)}</td><td className="num">{fmt.n(k.volume)}</td></tr>
                ))}</tbody>
              </table>
              <div className="tiny faint" style={{ marginTop: 8 }}>Position & clicks: Search Console (verified). *Volume: DataForSEO estimate.</div>
            </div>
          ) : <div className="empty small">No keyword data yet. Connect Search Console and add keywords.</div>}
        </Card>
      </div>

      <div className="grid g3">
        <Card title="SEO health history">
          {ch.health_history?.length ? (
            <ChartBox theme={theme} height={220} fill={false} labels={ch.health_history.map((h) => fmt.date(h.day))}
              options={{ y: { min: 0, max: 100 } }}
              datasets={[{ label: "Overall", data: ch.health_history.map((h) => h.overall) }, { label: "Technical", data: ch.health_history.map((h) => h.technical) }]} />
          ) : <div className="empty small">Run a site scan to start the history.</div>}
        </Card>
        <Card title="Device-wise performance">
          {ch.devices?.rows?.length ? (
            <ChartBox theme={theme} type="doughnut" height={220} labels={ch.devices.rows.map((d) => d.device)} datasets={[{ label: "Clicks", data: ch.devices.rows.map((d) => d.clicks) }]} />
          ) : <NotConnected reason="Search Console not connected." />}
        </Card>
        <Card title="Country-wise traffic">
          {ch.countries?.rows?.length ? (
            <ChartBox theme={theme} type="bar" horizontal height={220} labels={ch.countries.rows.slice(0, 8).map((d) => d.country.toUpperCase())} datasets={[{ label: "Clicks", data: ch.countries.rows.slice(0, 8).map((d) => d.clicks) }]} legend={false} />
          ) : <NotConnected reason="Search Console not connected." />}
        </Card>
      </div>

      <div className="grid g2">
        <Card title="Click-through rate & impressions">
          {ch.ctr ? (
            <ChartBox theme={theme} height={220} labels={ch.ctr.day.map((p) => p.period)} options={{ y2: { beginAtZero: true } }}
              datasets={[{ label: "CTR", data: ch.ctr.day.map((p) => +(p.value * 100).toFixed(2)) }, { label: "Impressions", data: (ch.impressions?.day || []).map((p) => p.value), yAxisID: "y2", fill: false }]} />
          ) : <NotConnected reason="Search Console not connected." />}
        </Card>
        <Card title="Keyword ranking trend" right={<span className="tiny faint">lower is better</span>}>
          {ch.position || ch.tracked_rank_trend?.length ? (
            <ChartBox theme={theme} height={220} fill={false} options={{ y: { reverse: true } }}
              labels={(ch.position?.day || ch.tracked_rank_trend).map((p) => p.period || p.day)}
              datasets={[...(ch.position ? [{ label: "Avg position (GSC)", data: ch.position.day.map((p) => p.value) }] : []),
                ...(ch.tracked_rank_trend?.length && !ch.position ? [{ label: "Tracked keywords avg (SERP)", data: ch.tracked_rank_trend.map((p) => p.avg_position) }] : [])]} />
          ) : <NotConnected reason="Connect Search Console or DataForSEO to see ranking trends." />}
        </Card>
      </div>

      <div className="grid g2">
        <Card title="Top performing pages">
          {ch.top_pages ? (
            <DataTable search={false} pageSize={8} rows={ch.top_pages.rows} columns={[
              { key: "page", label: "Page", render: (r) => <Url href={r.page} /> },
              { key: "clicks", label: "Clicks", num: true, render: (r) => fmt.n(r.clicks) },
              { key: "impressions", label: "Impr.", num: true, render: (r) => fmt.n(r.impressions) },
              { key: "position", label: "Pos", num: true, render: (r) => r.position.toFixed(1) }]} />
          ) : <NotConnected reason="Search Console not connected." />}
        </Card>
        <Card title="Underperforming pages">
          {ch.underperforming_pages ? (
            <DataTable search={false} pageSize={8} rows={ch.underperforming_pages.rows} empty="No underperforming pages found for this period." columns={[
              { key: "page", label: "Page", render: (r) => <><Url href={r.page} /><div className="t-sub">{r.reasons.join("; ")}</div></> },
              { key: "impressions", label: "Impr.", num: true, render: (r) => fmt.n(r.impressions) },
              { key: "ctr", label: "CTR", num: true, render: (r) => fmt.pct(r.ctr * 100) }]} />
          ) : <NotConnected reason="Search Console not connected." />}
        </Card>
      </div>

      <div className="grid g3">
        <Card title="AI daily summary" className="ai-panel" right={<Bot size={16} className="muted" />}>
          {data.ai_daily_summary ? (
            <div className="stack" style={{ gap: 8 }}>
              <div style={{ fontWeight: 600 }}>{data.ai_daily_summary.headline}</div>
              <ul style={{ margin: 0, paddingLeft: 18 }}>{data.ai_daily_summary.bullets.map((b, i) => <li key={i} className="small" style={{ marginBottom: 4 }}>{b}</li>)}</ul>
              <div className="tiny faint">{data.ai_daily_summary.kind === "ai" ? "AI-written from platform data" : "Rule-based (Claude not connected)"} · {fmt.dt(data.ai_daily_summary.generated_at)}</div>
            </div>
          ) : <div className="small muted">Generated by the daily automation run. <Link to="/automation">Run it now</Link>.</div>}
        </Card>
        <Card title="Connections & sync" right={<Link to="/settings/connections" className="small">Manage</Link>}>
          <div className="stack" style={{ gap: 8 }}>
            {data.connections.map((s) => (
              <div key={s.service} className="row nowrap" style={{ gap: 8 }}>
                <span style={{ flex: 1 }} className="small">{s.label}</span>
                <span className="tiny faint">{s.last_sync_at ? `synced ${fmt.ago(s.last_sync_at)}` : ""}</span>
                <StateBadge s={s.status} />
              </div>
            ))}
          </div>
        </Card>
        <Card title="Schedule & approvals">
          <div className="stack" style={{ gap: 10 }}>
            <div className="row nowrap"><CalendarClock size={15} className="muted" /><span className="small" style={{ flex: 1 }}>Next scheduled scan</span><span className="mono small">{fmt.dt(sched.next_scheduled_scan)}</span></div>
            <div className="row nowrap"><RefreshCw size={15} className="muted" /><span className="small" style={{ flex: 1 }}>Last successful scan</span><span className="mono small">{fmt.dt(sched.last_successful_scan)}</span></div>
            <div className="row nowrap"><ClipboardCheck size={15} className="muted" /><span className="small" style={{ flex: 1 }}>Changes waiting for approval</span><Link to="/approvals" className="mono">{data.pending_approvals}</Link></div>
            <hr style={{ margin: "4px 0" }} />
            <div className="tiny muted">Recent alerts</div>
            {data.alerts.length === 0 && <div className="tiny faint">No alerts.</div>}
            {data.alerts.slice(0, 4).map((a) => <div key={a.id} className="small row nowrap" style={{ gap: 6 }}><span className={`chip ${a.severity}`}>{a.kind.split("_")[0]}</span><span className="ellipsis">{a.title}</span></div>)}
          </div>
        </Card>
      </div>
      <div className="tiny faint">Health score bands: {BANDS.map((b) => `${b.label} ${b.min}–${b.max}`).join(" · ")}. Every number shows its source; unavailable metrics are never estimated.</div>
    </>
  );
}
