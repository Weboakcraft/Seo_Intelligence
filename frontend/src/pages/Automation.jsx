import { useState } from "react";
import { PlayCircle } from "lucide-react";
import { api, fmt } from "../api";
import { Card, DataTable, ErrorBox, Loading, Modal, PageHead, StateBadge, useAction, useApi, useApp, useInterval } from "../ui";

function RunDetail({ id, onClose }) {
  const r = useApi(id ? `/api/automation/runs/${id}` : null, [id]);
  useInterval(r.reload, 3000, r.data?.status === "running" || r.data?.status === "queued");
  const d = r.data;
  return (
    <Modal open={!!id} onClose={onClose} title={d ? `${d.label} · run #${d.id}` : "Run"} wide>
      {r.loading && !d && <Loading />}
      {d && (
        <div className="stack">
          <div className="row"><StateBadge s={d.status} /><span className="small muted">{d.trigger} · {d.requested_by} · attempt {d.attempts} · {d.duration_s ? `${d.duration_s}s` : "…"}</span></div>
          {d.progress && <div><div className="small muted">Crawling: {d.progress.crawled}/{d.progress.max} · {d.progress.stage}</div><div className="progress"><i style={{ width: `${(d.progress.crawled / (d.progress.max || 1)) * 100}%` }} /></div></div>}
          <DataTable search={false} rows={d.tasks.map((t, i) => ({ id: i, ...t }))} columns={[{ key: "task", label: "Task" }, { key: "status", label: "Status", render: (t) => <StateBadge s={t.status} /> }, { key: "attempts", label: "Tries", num: true }, { key: "duration_s", label: "Seconds", num: true }, { key: "error", label: "Message", render: (t) => <span className="small">{t.error}</span> }]} />
          <h4>Execution log</h4>
          <div style={{ maxHeight: 320, overflow: "auto", background: "var(--card-2)", borderRadius: 10, padding: 10 }}>
            {(d.logs || []).map((l, i) => <div key={i} className="mono tiny" style={{ color: l.level === "ERROR" ? "var(--red)" : l.level === "WARN" ? "var(--amber)" : undefined }}>{fmt.dt(l.ts)} {l.level} {l.message}</div>)}
          </div>
        </div>
      )}
    </Modal>
  );
}

export default function Automation() {
  const { can } = useApp();
  const { data, error, loading, reload } = useApi("/api/automation");
  const [busy, run] = useAction();
  const [open, setOpen] = useState(null);
  const active = (data?.schedule?.active || []).length > 0;
  useInterval(reload, 4000, active);
  const go = (job) => run(() => api("/api/automation/run", { method: "POST", body: { job } }), "Queued — the worker picks it up within ~15 seconds.").then((r) => { reload(); setOpen(r.id); });
  if (loading && !data) return <Loading />;
  if (error) return <ErrorBox error={error} onRetry={reload} />;
  const s = data.schedule;
  return (
    <>
      <PageHead title="Automation Engine" sub={`Scheduled analysis only — automation never publishes or changes the website. Times are ${s.timezone}. A separate worker process runs the jobs.`}
        actions={can("run_scans") && <button className="btn primary" disabled={busy || active} onClick={() => go("audit")}><PlayCircle /> Scan now</button>} />
      <div className="grid g4">
        <div className="card kpi"><div className="kpi-label">Last successful scan</div><div className="kpi-value" style={{ fontSize: 18 }}>{fmt.dt(s.last_successful_scan)}</div><div className="kpi-foot">{fmt.ago(s.last_successful_scan)}</div></div>
        <div className="card kpi"><div className="kpi-label">Next scheduled scan</div><div className="kpi-value" style={{ fontSize: 18 }}>{fmt.dt(s.next_scheduled_scan)}</div><div className="kpi-foot">daily job</div></div>
        <div className="card kpi"><div className="kpi-label">Running now</div><div className="kpi-value" style={{ fontSize: 18 }}>{active ? s.active.map((a) => `${a.job} (${a.status})`).join(", ") : "Idle"}</div></div>
        <div className="card kpi"><div className="kpi-label">Failed runs (last 50)</div><div className="kpi-value" style={{ fontSize: 22, color: "var(--red)" }}>{data.runs.filter((r) => r.status === "failed").length}</div></div>
      </div>
      <div className="grid g3">
        {["daily", "weekly", "monthly"].map((j) => (
          <Card key={j} title={s[j].label} right={can("run_scans") && <button className="btn xs" disabled={busy || active} onClick={() => go(j)}>Run now</button>}>
            <div className="small">Next: <b className="mono">{fmt.dt(s[j].next_run)}</b></div>
            <div className="small">Last success: <span className="mono">{fmt.dt(s[j].last_success)}</span> {s[j].last_status && <StateBadge s={s[j].last_status} />}</div>
            <ul className="tiny muted" style={{ paddingLeft: 16, marginBottom: 0 }}>{data.jobs[j].tasks.map((t) => <li key={t}>{t}</li>)}</ul>
          </Card>
        ))}
      </div>
      <Card title="Scan & job history">
        <DataTable rows={data.runs} pageSize={20} onRowClick={(r) => setOpen(r.id)} columns={[
          { key: "id", label: "Run", render: (r) => <span className="mono small">#{r.id}</span> }, { key: "label", label: "Job" },
          { key: "trigger", label: "Trigger" }, { key: "status", label: "Status", render: (r) => <StateBadge s={r.status} /> },
          { key: "started_at", label: "Started", render: (r) => fmt.dt(r.started_at || r.queued_at) }, { key: "duration_s", label: "Duration", num: true, render: (r) => (r.duration_s ? `${r.duration_s}s` : "—") },
          { key: "tasks_ok", label: "OK", num: true }, { key: "tasks_failed", label: "Failed", num: true, render: (r) => <span style={{ color: r.tasks_failed ? "var(--red)" : undefined }}>{r.tasks_failed}</span> },
          { key: "tasks_skipped", label: "Skipped", num: true }, { key: "attempts", label: "Attempt", num: true }]} />
        <div className="tiny faint" style={{ marginTop: 8 }}>Skipped = data source not connected (not a failure). Failed tasks retry with back-off; failed scheduled runs are re-queued hourly (max 3 attempts). Scheduled runs are unique per day/week/month, so reports are never duplicated.</div>
      </Card>
      <RunDetail id={open} onClose={() => setOpen(null)} />
    </>
  );
}
