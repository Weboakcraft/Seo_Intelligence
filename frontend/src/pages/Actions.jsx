import { useState } from "react";
import { RefreshCw } from "lucide-react";
import { api, fmt } from "../api";
import { Basis, Card, DataTable, Drawer, ErrorBox, Field, KV, Loading, PageHead, StateBadge, Tabs, Url, useAction, useApi, useApp } from "../ui";

const ST = ["Pending", "In Progress", "Completed", "Rejected"];

export default function Actions() {
  const { can } = useApp();
  const [status, setStatus] = useState("");
  const { data, error, loading, reload } = useApi(`/api/actions?status=${encodeURIComponent(status)}`, [status]);
  const [open, setOpen] = useState(null);
  const [busy, run] = useAction();
  const save = (patch) => run(() => api(`/api/actions/${open.id}`, { method: "PATCH", body: patch }), "Task updated.").then((r) => { setOpen(r); reload(); });
  return (
    <>
      <PageHead title="SEO Action Plan" sub="Every recommendation becomes a task. The top 10 are re-ranked daily; audit tasks close themselves when the next audit confirms the fix."
        actions={can("manage_seo_data") && <button className="btn" disabled={busy} onClick={() => run(() => api("/api/actions/sync", { method: "POST" }), "Action plan synced.").then(reload)}><RefreshCw /> Sync</button>} />
      <ErrorBox error={error} onRetry={reload} />
      {loading && !data ? <Loading /> : (
        <>
          <Card title="Top 10 actions today">
            <div className="grid g2" style={{ gap: 10 }}>
              {(data?.top10 || []).map((t, i) => (
                <div key={t.id} className="cat-card" onClick={() => setOpen(t)}>
                  <div className="row nowrap"><span className="mono tiny muted">#{i + 1} · {t.task_code}</span><span className={`badge ${t.priority === "P1" ? "red" : t.priority === "P2" ? "amber" : ""}`}>{t.priority}</span><StateBadge s={t.status} /></div>
                  <div className="small" style={{ fontWeight: 600, marginTop: 6 }}>{t.problem}</div>
                  <div className="tiny muted ellipsis" style={{ marginTop: 2 }}>{t.recommended_action}</div>
                </div>
              ))}
              {(data?.top10 || []).length === 0 && <div className="empty small">No open tasks. Run a site scan to generate the action plan.</div>}
            </div>
          </Card>
          <Tabs value={status} onChange={setStatus} tabs={[{ key: "", label: "All" }, ...ST.map((s) => ({ key: s, label: s, n: data?.counts?.[s] || 0 }))]} />
          <DataTable rows={data?.items || []} pageSize={30} onRowClick={setOpen} columns={[
            { key: "task_code", label: "Task ID", render: (t) => <span className="mono small">{t.task_code}</span> },
            { key: "category", label: "Category" },
            { key: "problem", label: "Problem", render: (t) => <div style={{ maxWidth: 380 }}><div className="small t-title">{t.problem}</div><div className="tiny muted ellipsis">{t.recommended_action}</div></div> },
            { key: "priority", label: "Priority", render: (t) => <span className={`badge ${t.priority === "P1" ? "red" : t.priority === "P2" ? "amber" : ""}`}>{t.priority}</span> },
            { key: "status", label: "Status", render: (t) => <StateBadge s={t.status} /> },
            { key: "assigned_to", label: "Assigned" },
            { key: "created_at", label: "Created", render: (t) => fmt.date(t.created_at) },
            { key: "completed_at", label: "Completed", render: (t) => fmt.date(t.completed_at) },
            { key: "evidence_basis", label: "Basis", render: (t) => <Basis b={t.evidence_basis} /> }]} />
        </>
      )}
      <Drawer open={!!open} onClose={() => setOpen(null)} title={open && <><span className="mono small">{open.task_code}</span><div style={{ fontWeight: 650 }}>{open.category}</div></>}>
        {open && (
          <>
            <KV items={[["Problem", open.problem], ["Recommended action", open.recommended_action], ["Priority", open.priority], ["Expected benefit", open.expected_benefit],
              ["Before", open.before_status], ["After", open.after_status], ["Actual result", open.actual_result], ["Created", fmt.dt(open.created_at)], ["Completed", fmt.dt(open.completed_at)],
              ["Source", `${open.source} · ${open.source_ref}`], ["Basis", <Basis b={open.evidence_basis} />]]} />
            {open.urls?.length > 0 && <Card title={`Affected URLs (${open.urls.length})`} className="flat">{open.urls.slice(0, 25).map((u) => <div key={u}><Url href={u} /></div>)}</Card>}
            {can("manage_seo_data") && (
              <Card title="Update" className="flat">
                <div className="row">{ST.map((s) => <button key={s} className={`btn sm ${open.status === s ? "primary" : ""}`} disabled={busy} onClick={() => save({ status: s })}>{s}</button>)}</div>
                <div className="grid g2" style={{ marginTop: 12 }}>
                  <Field label="Assigned to"><input className="input" defaultValue={open.assigned_to} onBlur={(e) => e.target.value !== open.assigned_to && save({ assigned_to: e.target.value })} /></Field>
                  <Field label="Actual result"><input className="input" defaultValue={open.actual_result} onBlur={(e) => e.target.value !== open.actual_result && save({ actual_result: e.target.value })} /></Field>
                </div>
              </Card>
            )}
          </>
        )}
      </Drawer>
    </>
  );
}
