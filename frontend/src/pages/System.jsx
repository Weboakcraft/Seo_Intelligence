import { useState } from "react";
import { DatabaseBackup } from "lucide-react";
import { api, fmt } from "../api";
import { Card, DataTable, ErrorBox, Loading, PageHead, Tabs, useAction, useApi, useApp } from "../ui";

export default function System() {
  const { can } = useApp();
  const [tab, setTab] = useState("audit");
  const [q, setQ] = useState("");
  const logs = useApi(tab === "audit" ? `/api/system/audit-logs?q=${encodeURIComponent(q)}` : null, [tab, q]);
  const usage = useApi(tab === "usage" ? "/api/system/api-usage" : null, [tab]);
  const errs = useApi(tab === "errors" ? "/api/system/errors" : null, [tab]);
  const backups = useApi(tab === "backups" ? "/api/system/backups" : null, [tab]);
  const [busy, run] = useAction();
  if (!can("view_system")) return <><PageHead title="System & Logs" /><Card><div className="empty">Your role cannot view system logs.</div></Card></>;
  return (
    <>
      <PageHead title="System & Logs" sub="Audit trail of every action, external API usage, error monitoring and database backups." />
      <Tabs value={tab} onChange={setTab} tabs={[{ key: "audit", label: "Audit log" }, { key: "usage", label: "API usage" }, { key: "errors", label: "Errors" }, { key: "backups", label: "Backups" }]} />
      {tab === "audit" && (
        <>
          <input className="input" style={{ width: 320 }} placeholder="Search action, user or target…" value={q} onChange={(e) => setQ(e.target.value)} />
          <ErrorBox error={logs.error} />
          {logs.loading && !logs.data ? <Loading /> : <DataTable search={false} rows={logs.data || []} pageSize={50} columns={[{ key: "ts", label: "Time", render: (l) => <span className="mono small nowrap">{fmt.dt(l.ts)}</span> }, { key: "user", label: "User" }, { key: "action", label: "Action", render: (l) => <span className="mono small">{l.action}</span> }, { key: "target", label: "Target", render: (l) => <span className="small break">{l.target}</span> }, { key: "detail", label: "Detail", render: (l) => <span className="tiny faint mono break">{JSON.stringify(l.detail).slice(0, 160)}</span> }, { key: "ip", label: "IP" }]} />}
        </>
      )}
      {tab === "usage" && (usage.loading ? <Loading /> : usage.data && (
        <>
          <Card title={`External API calls — last ${usage.data.days} days`}>
            <DataTable search={false} rows={usage.data.providers.map((p) => ({ id: p.provider, ...p }))} columns={[{ key: "provider", label: "Provider" }, { key: "calls", label: "Calls", num: true }, { key: "errors", label: "Errors", num: true }, { key: "avg_latency_ms", label: "Avg ms", num: true }, { key: "units", label: "Units", num: true }]} />
            <div className="tiny faint" style={{ marginTop: 8 }}>{usage.data.units_note}</div>
          </Card>
          <Card title="Recent API errors"><DataTable rows={usage.data.recent_errors.map((e, i) => ({ id: i, ...e }))} columns={[{ key: "ts", label: "Time", render: (e) => fmt.dt(e.ts) }, { key: "provider", label: "Provider" }, { key: "endpoint", label: "Endpoint", render: (e) => <span className="mono tiny">{e.endpoint}</span> }, { key: "status", label: "HTTP", num: true }, { key: "error", label: "Error", render: (e) => <span className="tiny">{e.error}</span> }]} /></Card>
        </>
      ))}
      {tab === "errors" && (errs.loading ? <Loading /> : <DataTable rows={errs.data || []} empty="No errors recorded." columns={[{ key: "ts", label: "Time", render: (e) => fmt.dt(e.ts) }, { key: "source", label: "Source", render: (e) => <span className="mono small">{e.source}</span> }, { key: "message", label: "Message", render: (e) => <details><summary className="small">{e.message.slice(0, 160)}</summary><pre className="mono tiny" style={{ whiteSpace: "pre-wrap" }}>{e.detail}</pre></details> }]} />)}
      {tab === "backups" && (
        <Card title="Database backups" right={can("manage_settings") && <button className="btn sm primary" disabled={busy} onClick={() => run(() => api("/api/system/backups", { method: "POST" })).then((r) => { backups.reload(); alert(r.message); })}><DatabaseBackup /> Back up now</button>}>
          <div className="small muted" style={{ marginBottom: 10 }}>A backup runs daily. Old backups are removed after the retention period. For managed PostgreSQL, also enable your host's automated backups.</div>
          <DataTable search={false} rows={(backups.data || []).map((b) => ({ id: b.name, ...b }))} empty="No backups yet." columns={[{ key: "name", label: "File", render: (b) => <span className="mono small">{b.name}</span> }, { key: "size_kb", label: "KB", num: true }, { key: "created", label: "Created", render: (b) => fmt.dt(b.created) }]} />
        </Card>
      )}
    </>
  );
}
