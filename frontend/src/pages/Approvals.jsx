import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { AlertTriangle, CheckCircle2, Clock, Download, Edit3, Eye, History, Plus, RotateCcw, ShieldAlert, ThumbsDown, ThumbsUp, Wrench } from "lucide-react";
import DOMPurify from "dompurify";
import { api, download, fmt } from "../api";
import { Card, DataTable, Drawer, ErrorBox, Field, KV, Loading, Modal, PageHead, StateBadge, Tabs, Url, useAction, useApi, useApp } from "../ui";

const STATES = ["Pending", "Approved", "In Progress", "Implemented", "Verified", "Failed", "Rejected"];
const RISK = { low: "green", medium: "amber", high: "red", critical: "red" };

function SnippetPreview({ title, desc, url }) {
  return (
    <div className="serp">
      <div className="u">{url}</div>
      <div className="ti">{title || <i style={{ color: "#999" }}>(no title)</i>}</div>
      <div className="de">{desc}</div>
    </div>
  );
}

function strip(html) { return (html || "").replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim(); }

export function ProposalDrawer({ id, onClose, onChanged }) {
  const { can } = useApp();
  const { data: p, error, loading, reload, setData } = useApi(id ? `/api/approvals/${id}` : null, [id]);
  const [mode, setMode] = useState(null); // edit | reject | revise | confirm
  const [text, setText] = useState("");
  const [busy, run] = useAction();
  const [result, setResult] = useState(null);
  const [confirmText, setConfirmText] = useState("");
  useEffect(() => { setMode(null); setResult(null); setConfirmText(""); }, [id]);
  if (!id) return null;
  const refresh = (r) => { setData(r.proposal ? { ...p, ...r.proposal } : { ...p, ...r }); reload(); onChanged?.(); };
  const act = (path, body, msg) => run(() => api(`/api/approvals/${id}/${path}`, { method: "POST", body: body || {} }), msg).then((r) => { refresh(r); return r; });
  const approve = () => act("approve", { version: p.version, content_hash: p.content_hash }, `${p.change_code} v${p.version} approved.`);
  const implement = () => act("implement", null).then((r) => setResult(r.result));
  const save = () => run(() => api(`/api/approvals/${id}`, { method: "PATCH", body: { proposed_value: text, note: "edited in Approval Centre" } }), "New version saved — it needs approval again.").then((r) => { refresh(r); setMode(null); });

  return (
    <Drawer open onClose={onClose} title={p ? <><div className="row" style={{ gap: 8 }}><span className="mono small">{p.change_code}</span><span className="tiny muted">version {p.version}</span><StateBadge s={p.state} /></div>
      <div style={{ fontWeight: 650, marginTop: 2 }}>{p.change_type.replaceAll("_", " ")} · <span className="muted small">{p.category}</span></div></> : "Proposal"}>
      {loading && !p && <Loading />}
      <ErrorBox error={error} />
      {p && (
        <>
          {p.high_risk && <div className="notice warn row"><ShieldAlert size={16} /> High-risk change ({p.risk_level}). After approval it needs a separate typed confirmation before anything can be implemented.</div>}
          <KV items={[["Affected URL", p.change_type === "disavow" ? p.url : <Url href={p.url} short={false} />], p.target_selector && ["Target element", <span className="mono small break">{p.target_selector}</span>],
            ["Reason (AI)", p.reason], ["SEO benefit", p.seo_benefit], ["Potential risk", p.potential_risk], ["Priority", p.priority],
            ["Risk level", <span className={`badge ${RISK[p.risk_level]}`}>{p.risk_level}</span>], ["Author", p.author === "ai" ? "AI (Claude)" : p.author === "rule" ? "Rule-based" : "Team member"],
            ["Approval", <StateBadge s={p.approval_status} />], ["Implementation", <StateBadge s={p.implementation_status} />],
            ["Method", p.implementation_method === "shopify_api" ? "Shopify API (SEO fields only, after approval)" : "Manual — implementation package"],
            p.approved_by && ["Approved", `${p.approved_by} · ${fmt.dt(p.approved_at)} · v${p.approved_version}${p.approval_valid ? "" : " (void — changed since)"}`],
            p.verified_at && ["Verified on live site", fmt.dt(p.verified_at)]]} />

          <div className="diff">
            <div><div className="lbl">Existing value</div><div className="side before">{p.existing_value || <i className="faint">(empty)</i>}</div></div>
            <div><div className="lbl">Proposed value</div><div className="side after">{p.proposed_value}</div></div>
          </div>
          {(p.change_type === "seo_title" || p.change_type === "meta_description") && (
            <div className="grid g2">
              <div><div className="lbl tiny muted" style={{ marginBottom: 6 }}>GOOGLE PREVIEW — BEFORE</div>
                <SnippetPreview url={p.url} title={p.change_type === "seo_title" ? p.existing_value : "(current title)"} desc={p.change_type === "meta_description" ? p.existing_value : "(current description)"} /></div>
              <div><div className="lbl tiny muted" style={{ marginBottom: 6 }}>GOOGLE PREVIEW — AFTER</div>
                <SnippetPreview url={p.url} title={p.change_type === "seo_title" ? p.proposed_value : "(current title)"} desc={p.change_type === "meta_description" ? p.proposed_value : "(current description)"} /></div>
            </div>
          )}
          {p.change_type === "content" && <Card title="Rendered preview of the proposed content" className="flat">
            <div className="html-preview small" dangerouslySetInnerHTML={{ __html: DOMPurify.sanitize(p.proposed_value) }} /></Card>}

          {/* ---------------------------------------------------------------- actions */}
          {["Pending", "Approved", "Rejected", "Failed"].includes(p.state) ? <Card title="Decision" className="flat">
            <div className="row">
              {can("approve_changes") && p.state === "Pending" && <button className="btn success" disabled={busy} onClick={approve}><ThumbsUp /> Approve v{p.version}</button>}
              {can("approve_changes") && ["Pending", "Approved"].includes(p.state) && <button className="btn danger" disabled={busy} onClick={() => { setMode("reject"); setText(""); }}><ThumbsDown /> Reject</button>}
              {can("manage_seo_data") && !["Implemented", "Verified", "In Progress"].includes(p.state) && <button className="btn" onClick={() => { setMode("edit"); setText(p.proposed_value); }}><Edit3 /> Edit</button>}
              {can("manage_seo_data") && ["Pending", "Approved"].includes(p.state) && <button className="btn" onClick={() => { setMode("revise"); setText(""); }}><RotateCcw /> Request AI revision</button>}
              {can("manage_seo_data") && p.approval_status === "Pending" && <button className="btn ghost" disabled={busy} onClick={() => act("save-for-later", { note: "" }, "Saved for later.")}><Clock /> Save for later</button>}
            </div>
            {!can("approve_changes") && <div className="tiny muted" style={{ marginTop: 8 }}>Only administrators can approve, reject or implement changes.</div>}
            {mode === "edit" && (
              <div className="stack" style={{ marginTop: 12 }}>
                <textarea className="textarea code" rows={8} value={text} onChange={(e) => setText(e.target.value)} />
                {(p.change_type === "seo_title" || p.change_type === "meta_description") && <div className="tiny muted">{text.length} characters</div>}
                <div className="row"><button className="btn primary" disabled={busy || !text.trim()} onClick={save}>Save as version {p.version + 1}</button><button className="btn ghost" onClick={() => setMode(null)}>Cancel</button></div>
                <div className="tiny faint">Saving creates a new version. Any earlier approval becomes void and the change must be approved again.</div>
              </div>
            )}
            {mode === "reject" && (
              <div className="stack" style={{ marginTop: 12 }}>
                <textarea className="textarea" rows={3} placeholder="Reason (optional)" value={text} onChange={(e) => setText(e.target.value)} />
                <div className="row"><button className="btn danger" disabled={busy} onClick={() => act("reject", { note: text }, "Rejected.").then(() => setMode(null))}>Confirm reject</button><button className="btn ghost" onClick={() => setMode(null)}>Cancel</button></div>
              </div>
            )}
            {mode === "revise" && (
              <div className="stack" style={{ marginTop: 12 }}>
                <textarea className="textarea" rows={3} placeholder="What should the AI change? e.g. 'Shorter, mention Delhi factory, no warranty claims'" value={text} onChange={(e) => setText(e.target.value)} />
                <div className="row"><button className="btn purple" disabled={busy || text.trim().length < 3} onClick={() => run(() => api(`/api/approvals/${id}/request-revision`, { method: "POST", body: { instructions: text } }), "Revision requested.").then((r) => { refresh(r); setMode(null); })}>Request revision</button><button className="btn ghost" onClick={() => setMode(null)}>Cancel</button></div>
              </div>
            )}
          </Card> : <div className="notice ok small">Decision recorded: approved by {p.approved_by} ({fmt.dt(p.approved_at)}). The approved version is locked while it is implemented and verified.</div>}

          {p.approval_valid && (
            <Card title="Implementation" className="flat">
              {p.high_risk && !p.high_risk_confirmed_at && can("approve_changes") && (
                <div className="stack" style={{ marginBottom: 12 }}>
                  <div className="notice danger small"><AlertTriangle size={14} /> Separate confirmation required. Type <b className="mono">CONFIRM {p.change_code}</b> to confirm you understand the risk.</div>
                  <div className="row"><input className="input mono" style={{ maxWidth: 280 }} value={confirmText} onChange={(e) => setConfirmText(e.target.value)} placeholder={`CONFIRM ${p.change_code}`} aria-label="Type the confirmation phrase" />
                    <button className="btn danger" disabled={busy || confirmText.trim() !== `CONFIRM ${p.change_code}`} onClick={() => act("confirm-high-risk", { typed: confirmText.trim() }, "High-risk change confirmed.").then(() => setConfirmText(""))}>Confirm</button></div>
                </div>
              )}
              <div className="row">
                {can("approve_changes") && ["Approved", "Failed"].includes(p.state) && p.implementation_status !== "Manual Action Required" &&
                  <button className="btn primary" disabled={busy || (p.high_risk && !p.high_risk_confirmed_at)} onClick={implement}><Wrench /> Implement approved change</button>}
                <button className="btn" onClick={() => download(`/api/approvals/${id}/package`, `${p.change_code}.md`)}><Download /> Implementation package</button>
                {can("approve_changes") && ["Manual Action Required", "Failed"].includes(p.implementation_status) &&
                  <button className="btn success" disabled={busy} onClick={() => act("mark-applied", { note: "applied manually" }, null).then((r) => setResult(r.result))}><CheckCircle2 /> I applied it — verify</button>}
                {["Implemented", "Failed", "Verified"].includes(p.implementation_status) && can("manage_seo_data") &&
                  <button className="btn" disabled={busy} onClick={() => act("verify", {}, null).then((r) => setResult(r.result))}><Eye /> Verify on live site</button>}
              </div>
              {result && (
                <div className={`notice ${result.ok === false || result.verification?.ok === false ? "warn" : "ok"} small`} style={{ marginTop: 12 }}>
                  {result.mode === "manual" && <>Manual implementation: download the package, apply the approved value in Shopify, then click “I applied it — verify”. {result.note}</>}
                  {result.mode === "api" && (result.ok ? <>Written through the Shopify API. Live check: {result.verification?.ok ? "verified ✔" : "not visible yet (store cache) — it will be re-checked automatically."}</> : <>Shopify write failed: {result.error}</>)}
                  {result.verification && result.mode === undefined && <>Live check {result.verification.ok ? "passed ✔ — marked Verified." : `failed — observed: ${JSON.stringify(result.verification.observed)}`}</>}
                  {result.ok !== undefined && result.mode === undefined && <>Live check {result.ok ? "passed ✔" : `failed — observed: ${JSON.stringify(result.observed)}`}</>}
                </div>
              )}
              {p.verification_detail?.checked_at && <div className="tiny muted" style={{ marginTop: 8 }}>Last live check {fmt.dt(p.verification_detail.checked_at)}: {p.verification_detail.ok ? "match" : "no match"} · observed: <span className="mono">{String(JSON.stringify(p.verification_detail.observed)).slice(0, 160)}</span></div>}
            </Card>
          )}

          <Card title={<span className="row nowrap" style={{ gap: 6 }}><History size={14} /> History</span>} className="flat">
            <div className="timeline">
              {p.events.map((e, i) => (
                <div key={i} className="tl-item">
                  <div className="row" style={{ gap: 8 }}><b className="small">{e.event.replaceAll("_", " ")}</b><span className="tiny muted">v{e.version} · {e.actor} · {fmt.dt(e.ts)}</span></div>
                  {Object.keys(e.detail || {}).length > 0 && <div className="tiny faint mono break">{JSON.stringify(e.detail).slice(0, 240)}</div>}
                </div>
              ))}
            </div>
          </Card>
        </>
      )}
    </Drawer>
  );
}

function NewProposal({ open, onClose, onCreated }) {
  const [f, setF] = useState({ change_type: "seo_title", url: "https://oakcraft.in/", existing_value: "", proposed_value: "", reason: "", priority: "Medium", category: "on_page" });
  const [busy, run] = useAction();
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });
  return (
    <Modal open={open} onClose={onClose} title="New change proposal" wide>
      <div className="grid g2">
        <Field label="Change type"><select className="select" value={f.change_type} onChange={set("change_type")}>
          {["seo_title", "meta_description", "h1", "content", "alt_text", "schema", "internal_link", "canonical", "redirect", "noindex", "robots", "other"].map((t) => <option key={t}>{t}</option>)}</select></Field>
        <Field label="Priority"><select className="select" value={f.priority} onChange={set("priority")}>{["Critical", "High", "Medium", "Low"].map((t) => <option key={t}>{t}</option>)}</select></Field>
        <Field label="Affected URL (oakcraft.in only)"><input className="input" value={f.url} onChange={set("url")} /></Field>
        <Field label="Category"><select className="select" value={f.category} onChange={set("category")}>{["on_page", "content", "technical", "images", "schema", "links", "local"].map((t) => <option key={t}>{t}</option>)}</select></Field>
      </div>
      <div className="stack" style={{ marginTop: 12 }}>
        <Field label="Existing value"><textarea className="textarea" rows={2} value={f.existing_value} onChange={set("existing_value")} /></Field>
        <Field label="Proposed value"><textarea className="textarea" rows={3} value={f.proposed_value} onChange={set("proposed_value")} /></Field>
        <Field label="Reason"><textarea className="textarea" rows={2} value={f.reason} onChange={set("reason")} /></Field>
        <div className="row"><button className="btn primary" disabled={busy || !f.proposed_value || f.reason.length < 3} onClick={() => run(() => api("/api/approvals", { method: "POST", body: f }), "Proposal created.").then((p) => { onCreated(p); onClose(); })}>Create proposal</button></div>
      </div>
    </Modal>
  );
}

export default function Approvals() {
  const { can } = useApp();
  const [params, setParams] = useSearchParams();
  const [state, setState] = useState("Pending");
  const [type, setType] = useState("");
  const [risk, setRisk] = useState("");
  const [creating, setCreating] = useState(false);
  const q = params.get("q") || "";
  const { data, error, loading, reload } = useApi(`/api/approvals?change_type=${type}&risk=${risk}&q=${encodeURIComponent(q)}`, [type, risk, q]);
  const openId = params.get("open");
  const setOpen = (id) => { const p = new URLSearchParams(params); id ? p.set("open", id) : p.delete("open"); setParams(p); };
  useEffect(() => { if (q) setState("All"); }, [q]);
  const counts = data?.counts || {};
  const rows = (data?.items || []).filter((x) => state === "All" || x.state === state);
  return (
    <>
      <PageHead title="Approval Centre" sub="Every website change is a versioned proposal. Nothing reaches oakcraft.in without explicit approval, and nothing is called done until it is verified on the live page."
        actions={can("manage_seo_data") && <button className="btn primary" onClick={() => setCreating(true)}><Plus /> New proposal</button>} />
      <Tabs value={state} onChange={setState} tabs={[...STATES.map((s) => ({ key: s, label: s, n: counts[s] || 0 })), { key: "All", label: "All", n: data?.items?.length || 0 }]} />
      <ErrorBox error={error} onRetry={reload} />
      {loading && !data ? <Loading /> : (
        <DataTable rows={rows} pageSize={25} onRowClick={(r) => setOpen(r.id)} empty={state === "Pending" ? "Nothing waiting for approval." : "No proposals in this state."}
          searchKeys={["change_code", "url", "proposed_value", "existing_value", "reason"]}
          toolbar={<>
            <select className="select" style={{ width: 170 }} value={type} onChange={(e) => setType(e.target.value)} aria-label="Type"><option value="">All change types</option>
              {["seo_title", "meta_description", "h1", "content", "alt_text", "schema", "internal_link", "canonical", "redirect", "noindex", "robots", "disavow", "other"].map((t) => <option key={t}>{t}</option>)}</select>
            <select className="select" style={{ width: 130 }} value={risk} onChange={(e) => setRisk(e.target.value)} aria-label="Risk"><option value="">Any risk</option>{["low", "medium", "high", "critical"].map((t) => <option key={t}>{t}</option>)}</select>
          </>}
          columns={[
            { key: "change_code", label: "Change ID", render: (r) => <><span className="mono small">{r.change_code}</span><div className="tiny faint">v{r.version}</div></> },
            { key: "category", label: "Category", render: (r) => <><div className="small">{r.change_type.replaceAll("_", " ")}</div><div className="tiny faint">{r.category}</div></> },
            { key: "url", label: "Affected URL", render: (r) => r.change_type === "disavow" ? <span className="mono small">{r.url}</span> : <Url href={r.url} /> },
            { key: "existing_value", label: "Existing", width: 190, render: (r) => <div className="small muted clamp3" style={{ width: 190 }}>{strip(r.existing_value).slice(0, 160) || "—"}</div> },
            { key: "proposed_value", label: "Proposed", width: 240, render: (r) => <div className="small clamp3" style={{ width: 240 }}>{strip(r.proposed_value).slice(0, 200)}</div> },
            { key: "seo_benefit", label: "SEO impact", width: 170, render: (r) => <div className="tiny muted clamp3" style={{ width: 170 }}>{r.seo_benefit || "—"}</div> },
            { key: "risk_level", label: "Risk", render: (r) => <span className={`badge ${RISK[r.risk_level]}`}>{r.risk_level}</span> },
            { key: "reason", label: "AI reason", width: 200, render: (r) => <div className="tiny muted clamp3" style={{ width: 200 }}>{r.reason}</div> },
            { key: "created_at", label: "Created", render: (r) => <span className="small nowrap">{fmt.date(r.created_at)}</span> },
            { key: "approval_status", label: "Approval", render: (r) => <StateBadge s={r.approval_status} /> },
            { key: "implementation_status", label: "Implementation", render: (r) => <StateBadge s={r.implementation_status} /> },
          ]} />
      )}
      <ProposalDrawer id={openId} onClose={() => setOpen(null)} onChanged={reload} />
      <NewProposal open={creating} onClose={() => setCreating(false)} onCreated={(p) => { reload(); setOpen(p.id); }} />
    </>
  );
}
