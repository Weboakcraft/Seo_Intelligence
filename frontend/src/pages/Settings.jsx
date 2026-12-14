import { useEffect, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { CheckCircle2, KeyRound, Lock, Plug, Save, Trash2 } from "lucide-react";
import { api, fmt } from "../api";
import { Card, DataTable, ErrorBox, Field, Loading, Modal, PageHead, StateBadge, Tabs, Toggle, useAction, useApi, useApp } from "../ui";

const SERVICE_PROVIDER = { gsc: "google", ga4: "google", pagespeed: "pagespeed", claude: "claude", dataforseo: "dataforseo", gbp: "gbp", shopify: "shopify", smtp: "smtp" };

function ProviderCard({ name, spec, services, onSaved }) {
  const { can, toast } = useApp();
  const [vals, setVals] = useState({});
  const [busy, run] = useAction();
  const mine = services.filter((s) => s.provider === name);
  const save = () => run(() => api(`/api/connections/${name}`, { method: "PUT", body: { values: vals } }), "Saved (encrypted). Now run the connection test.").then(() => { setVals({}); onSaved(); });
  const test = (svc) => run(() => api(`/api/connections/${svc}/test`, { method: "POST" })).then((r) => { toast(r.message, r.ok ? "success" : "error"); onSaved(); });
  const oauth = () => run(() => api("/api/oauth/google/start?service=gbp")).then((r) => { window.location.href = r.auth_url; });
  return (
    <Card title={spec.label} right={mine.map((s) => <StateBadge key={s.service} s={s.status} label={`${s.label}: ${s.status.replaceAll("_", " ")}`} />)}>
      <div className="small muted" style={{ marginBottom: 12 }}>{spec.help}</div>
      {can("manage_credentials") ? (
        <div className="grid g2">
          {spec.fields.map((f) => (
            <Field key={f.name} label={f.label} hint={spec.values?.[f.name] ? `Current: ${spec.values[f.name]}` : f.default ? `Default: ${f.default}` : undefined}>
              {f.type === "textarea" ? <textarea className="textarea code" rows={4} value={vals[f.name] || ""} onChange={(e) => setVals({ ...vals, [f.name]: e.target.value })} placeholder={spec.configured ? "(leave empty to keep the stored value)" : ""} autoComplete="off" />
                : <input className="input" type={f.secret ? "password" : "text"} autoComplete="off" value={vals[f.name] || ""} onChange={(e) => setVals({ ...vals, [f.name]: e.target.value })} placeholder={spec.configured && f.secret ? "(stored — leave empty to keep)" : ""} />}
            </Field>
          ))}
        </div>
      ) : <div className="small muted">Only administrators can view or change credentials.</div>}
      <div className="row" style={{ marginTop: 12 }}>
        {can("manage_credentials") && <button className="btn primary" disabled={busy || !Object.values(vals).some(Boolean)} onClick={save}><Save /> Save</button>}
        {can("manage_credentials") && mine.map((s) => <button key={s.service} className="btn" disabled={busy || (!spec.configured && !s.keyless_ok)} onClick={() => test(s.service)}><Plug /> Test {s.label}</button>)}
        {can("manage_credentials") && name === "gbp" && spec.configured && <button className="btn purple" disabled={busy} onClick={oauth}>Connect with Google (OAuth)</button>}
        <div className="spacer" />
        {can("manage_credentials") && spec.configured && <button className="btn ghost" onClick={() => window.confirm(`Delete stored ${spec.label} credentials?`) && run(() => api(`/api/connections/${name}`, { method: "DELETE" }), "Deleted.").then(onSaved)}><Trash2 /> Remove</button>}
      </div>
      {mine.map((s) => s.message && <div key={s.service} className={`notice ${s.status === "connected" ? "ok" : s.status === "failed" ? "danger" : "info"} small`} style={{ marginTop: 10 }}>
        <b>{s.label}:</b> {s.message} {s.last_test_at && <span className="faint">· tested {fmt.dt(s.last_test_at)}</span>}</div>)}
    </Card>
  );
}

function Connections() {
  const { data, error, loading, reload } = useApi("/api/connections");
  const [params] = useSearchParams();
  const { toast } = useApp();
  useEffect(() => { const o = params.get("oauth"); if (o) toast(o === "ok" ? "Google Business Profile connected and tested." : `OAuth: ${o.replaceAll("_", " ")}`, o === "ok" ? "success" : "error"); }, []);
  if (loading && !data) return <Loading />;
  if (error) return <ErrorBox error={error} />;
  return (
    <div className="stack">
      <div className="notice info small">Credentials are encrypted on the server (Fernet, MASTER_KEY) and never sent back to the browser. A service shows <b>connected</b> only after its last real connection test passed.</div>
      {Object.entries(data.providers).map(([name, spec]) => <ProviderCard key={name} name={name} spec={spec} services={data.services} onSaved={reload} />)}
    </div>
  );
}

function ListEditor({ value, onChange, placeholder }) {
  return <textarea className="textarea" rows={Math.min(10, Math.max(3, (value || []).length + 1))} value={(value || []).join("\n")} placeholder={placeholder} onChange={(e) => onChange(e.target.value.split("\n").map((x) => x.trim()).filter(Boolean))} />;
}

function Site() {
  const { can } = useApp();
  const { data, error, loading, reload } = useApi("/api/settings");
  const [s, setS] = useState(null);
  const [busy, run] = useAction();
  useEffect(() => { if (data) setS(structuredClone(data.settings)); }, [data]);
  if (loading || !s) return <Loading />;
  if (error) return <ErrorBox error={error} />;
  const ro = !can("manage_settings");
  const save = (key) => run(() => api(`/api/settings/${key}`, { method: "PUT", body: { value: s[key] } }), "Saved.").then(reload);
  const Row = ({ k, label, hint, children }) => (
    <div className="row nowrap" style={{ alignItems: "flex-end", gap: 10 }}><div style={{ flex: 1 }}><Field label={label} hint={hint}>{children}</Field></div>{!ro && <button className="btn sm" disabled={busy} onClick={() => save(k)}><Save /></button>}</div>
  );
  const srv = data.server;
  return (
    <div className="grid g2">
      <Card title="Managed website">
        <div className="stack">
          <div className="row"><Lock size={15} className="muted" /><b className="mono">{srv.site_url}</b><span className="badge">fixed project setting</span></div>
          <div className="small muted">This platform manages exactly one website. It cannot be changed from the app; competitors are research-only.</div>
          <div className="small">CMS publishing: {srv.cms_publish_enabled ? <span className="badge amber">enabled (SEO title/meta only, after approval)</span> : <span className="badge green">disabled — read-only</span>} · timezone {srv.timezone} · env {srv.env}</div>
        </div>
      </Card>
      <Card title="Google properties">
        <div className="stack">
          <Row k="gsc_property" label="Search Console property" hint="sc-domain:oakcraft.in or https://oakcraft.in/"><input className="input" disabled={ro} value={s.gsc_property || ""} onChange={(e) => setS({ ...s, gsc_property: e.target.value })} /></Row>
          <Row k="ga4_property_id" label="GA4 property ID" hint="Numbers only, from GA4 Admin → Property details"><input className="input" disabled={ro} value={s.ga4_property_id || ""} onChange={(e) => setS({ ...s, ga4_property_id: e.target.value })} /></Row>
          <Row k="lead_events" label="GA4 lead events (one per line)"><ListEditor value={s.lead_events} onChange={(v) => setS({ ...s, lead_events: v })} /></Row>
        </div>
      </Card>
      <Card title="Crawl & audit">
        <div className="stack">
          <Row k="crawl_max_pages" label="Max pages per crawl" hint="10–5000"><input className="input" type="number" disabled={ro} value={s.crawl_max_pages} onChange={(e) => setS({ ...s, crawl_max_pages: +e.target.value })} /></Row>
          <Row k="thin_content_words" label="Thin content threshold (words)"><input className="input" type="number" disabled={ro} value={s.thin_content_words} onChange={(e) => setS({ ...s, thin_content_words: +e.target.value })} /></Row>
          <Row k="large_image_kb" label="Large image threshold (KB)"><input className="input" type="number" disabled={ro} value={s.large_image_kb} onChange={(e) => setS({ ...s, large_image_kb: +e.target.value })} /></Row>
          <Row k="url_inspection_sample" label="URLs to inspect in Search Console per audit"><input className="input" type="number" disabled={ro} value={s.url_inspection_sample} onChange={(e) => setS({ ...s, url_inspection_sample: +e.target.value })} /></Row>
          <Row k="auto_prepare_proposals" label="AI fix proposals prepared per day" hint="Drafts only — every one still needs approval"><input className="input" type="number" disabled={ro} value={s.auto_prepare_proposals} onChange={(e) => setS({ ...s, auto_prepare_proposals: +e.target.value })} /></Row>
        </div>
      </Card>
      <Card title="Rank tracking & local">
        <div className="stack">
          <Row k="rank_devices" label="Devices (desktop / mobile)"><ListEditor value={s.rank_devices} onChange={(v) => setS({ ...s, rank_devices: v })} /></Row>
          <Row k="rank_locations" label="Locations (JSON)" hint='DataForSEO location names, e.g. {"label":"Delhi","location_name":"New Delhi,Delhi,India"}'>
            <textarea className="textarea code" rows={4} disabled={ro} defaultValue={JSON.stringify(s.rank_locations, null, 1)} onBlur={(e) => { try { setS({ ...s, rank_locations: JSON.parse(e.target.value) }); } catch { /* keep */ } }} /></Row>
          <Row k="local_cities" label="Target cities"><ListEditor value={s.local_cities} onChange={(v) => setS({ ...s, local_cities: v })} /></Row>
          <Row k="keyword_seed_topics" label="Keyword seed topics"><ListEditor value={s.keyword_seed_topics} onChange={(v) => setS({ ...s, keyword_seed_topics: v })} /></Row>
        </div>
      </Card>
      <Card title="Brand facts (AI guardrails)">
        <div className="stack">
          <div className="small muted">Content and proposals may only state confirmed facts. Unconfirmed claims are blocked and flagged.</div>
          <Field label="Confirmed facts"><ListEditor value={s.brand_facts.confirmed} onChange={(v) => setS({ ...s, brand_facts: { ...s.brand_facts, confirmed: v } })} /></Field>
          <Field label="To confirm — never state"><ListEditor value={s.brand_facts.to_confirm} onChange={(v) => setS({ ...s, brand_facts: { ...s.brand_facts, to_confirm: v } })} /></Field>
          {!ro && <button className="btn sm" disabled={busy} onClick={() => save("brand_facts")}><Save /> Save brand facts</button>}
        </div>
      </Card>
      <Card title="Business details (NAP) & reports">
        <div className="stack">
          {["business_name", "address", "city"].map((k) => <Field key={k} label={k.replace("_", " ")}><input className="input" disabled={ro} value={s.nap[k] || ""} onChange={(e) => setS({ ...s, nap: { ...s.nap, [k]: e.target.value } })} /></Field>)}
          <Field label="Phones"><ListEditor value={s.nap.phones} onChange={(v) => setS({ ...s, nap: { ...s.nap, phones: v } })} /></Field>
          <Field label="Emails"><ListEditor value={s.nap.emails} onChange={(v) => setS({ ...s, nap: { ...s.nap, emails: v } })} /></Field>
          {!ro && <button className="btn sm" disabled={busy} onClick={() => save("nap")}><Save /> Save business details</button>}
          <hr />
          <Row k="report_email_to" label="Email weekly/monthly PDF reports to"><input className="input" disabled={ro} value={s.report_email_to || ""} onChange={(e) => setS({ ...s, report_email_to: e.target.value })} /></Row>
          <div className="row"><Toggle on={!!s.report_email_enabled} disabled={ro} onChange={(v) => { setS({ ...s, report_email_enabled: v }); run(() => api("/api/settings/report_email_enabled", { method: "PUT", body: { value: v } }), "Saved."); }} /><span className="small">Send report emails (needs SMTP connection)</span></div>
          <Row k="schedule" label="Schedule (JSON)" hint='{"daily":"06:30","weekly":"MON 07:00","monthly":"1 07:30"} — restart the worker after changing'>
            <input className="input mono" disabled={ro} defaultValue={JSON.stringify(s.schedule)} onBlur={(e) => { try { setS({ ...s, schedule: JSON.parse(e.target.value) }); } catch { /* keep */ } }} /></Row>
        </div>
      </Card>
    </div>
  );
}

function Users() {
  const { user } = useApp();
  const { data, error, reload } = useApi("/api/users");
  const [busy, run] = useAction();
  const [n, setN] = useState(null);
  const [reset, setReset] = useState(null);
  if (error) return <ErrorBox error={error} />;
  return (
    <Card title="Users & roles" right={<button className="btn sm primary" onClick={() => setN({ email: "", name: "", role: "viewer", password: "" })}>Add user</button>}>
      <div className="small muted" style={{ marginBottom: 10 }}>Admin: everything incl. approvals, credentials, users · Manager: run scans, manage SEO data · Analyst: AI tools, keywords, reports · Viewer: read-only.</div>
      <DataTable rows={data || []} columns={[{ key: "email", label: "Email" }, { key: "name", label: "Name" },
        { key: "role", label: "Role", render: (u) => <select className="select" style={{ width: 130 }} value={u.role} disabled={u.id === user.id} onChange={(e) => run(() => api(`/api/users/${u.id}`, { method: "PATCH", body: { role: e.target.value } }), "Role updated.").then(reload)}>{["admin", "manager", "analyst", "viewer"].map((r) => <option key={r}>{r}</option>)}</select> },
        { key: "is_active", label: "Active", render: (u) => <Toggle on={u.is_active} disabled={u.id === user.id} onChange={(v) => run(() => api(`/api/users/${u.id}`, { method: "PATCH", body: { is_active: v } })).then(reload)} /> },
        { key: "last_login", label: "Last login", render: (u) => fmt.dt(u.last_login) },
        { key: "x", label: "", sort: false, render: (u) => <button className="btn xs" onClick={() => setReset(u)}>Reset password</button> }]} />
      <Modal open={!!n} onClose={() => setN(null)} title="Add user">{n && <div className="stack">
        {["email", "name"].map((k) => <Field key={k} label={k}><input className="input" value={n[k]} onChange={(e) => setN({ ...n, [k]: e.target.value })} /></Field>)}
        <Field label="Role"><select className="select" value={n.role} onChange={(e) => setN({ ...n, role: e.target.value })}>{["admin", "manager", "analyst", "viewer"].map((r) => <option key={r}>{r}</option>)}</select></Field>
        <Field label="Initial password" hint="10+ characters, mix of upper, lower, digits, symbols"><input className="input" type="password" autoComplete="new-password" value={n.password} onChange={(e) => setN({ ...n, password: e.target.value })} /></Field>
        <button className="btn primary" disabled={busy} onClick={() => run(() => api("/api/users", { method: "POST", body: n }), "User created.").then(() => { setN(null); reload(); })}>Create</button></div>}</Modal>
      <Modal open={!!reset} onClose={() => setReset(null)} title={`Reset password — ${reset?.email}`}>{reset && <ResetForm u={reset} done={() => setReset(null)} />}</Modal>
    </Card>
  );
}

function ResetForm({ u, done }) {
  const [p, setP] = useState("");
  const [busy, run] = useAction();
  return <div className="stack"><input className="input" type="password" autoComplete="new-password" value={p} onChange={(e) => setP(e.target.value)} />
    <button className="btn primary" disabled={busy || p.length < 10} onClick={() => run(() => api(`/api/users/${u.id}/reset-password`, { method: "POST", body: { new_password: p } }), "Password reset; the user's sessions were signed out.").then(done)}>Reset</button></div>;
}

function Tokens() {
  const { data, error, reload } = useApi("/api/tokens");
  const [busy, run] = useAction();
  const [name, setName] = useState("Google Sheets mirror");
  const [tok, setTok] = useState(null);
  if (error) return <ErrorBox error={error} />;
  return (
    <Card title="API tokens" right={<><input className="input" style={{ width: 220 }} value={name} onChange={(e) => setName(e.target.value)} /><button className="btn sm primary" disabled={busy} onClick={() => run(() => api("/api/tokens", { method: "POST", body: { name, role: "viewer" } })).then((r) => { setTok(r.token); reload(); })}><KeyRound /> Create read-only token</button></>}>
      <div className="small muted" style={{ marginBottom: 10 }}>For the Google Apps Script Sheets mirror and other read-only integrations. Only a hash is stored.</div>
      {tok && <div className="notice warn small" style={{ marginBottom: 10 }}>Copy this token now — it will not be shown again:<div className="mono break" style={{ marginTop: 6 }}>{tok}</div></div>}
      <DataTable rows={data || []} columns={[{ key: "name", label: "Name" }, { key: "prefix", label: "Prefix", render: (t) => <span className="mono">{t.prefix}…</span> }, { key: "role", label: "Role" },
        { key: "last_used", label: "Last used", render: (t) => fmt.ago(t.last_used) }, { key: "revoked", label: "Status", render: (t) => (t.revoked ? <span className="badge red">revoked</span> : <span className="badge green">active</span>) },
        { key: "x", label: "", sort: false, render: (t) => !t.revoked && <button className="btn xs danger" onClick={() => run(() => api(`/api/tokens/${t.id}`, { method: "DELETE" }), "Revoked.").then(reload)}>Revoke</button> }]} />
    </Card>
  );
}

function Account() {
  const { user, logout } = useApp();
  const [f, setF] = useState({ current_password: "", new_password: "" });
  const [busy, run] = useAction();
  return (
    <div className="grid g2">
      <Card title="Your account"><div className="stack small"><div><b>{user.email}</b> · {user.role}</div><div className="muted">Last login {fmt.dt(user.last_login)}</div>
        <button className="btn" onClick={() => run(() => api("/api/auth/logout-all", { method: "POST" }), "Signed out everywhere.").then(logout)}>Sign out of all sessions</button></div></Card>
      <Card title="Change password"><div className="stack">
        <Field label="Current password"><input className="input" type="password" autoComplete="current-password" value={f.current_password} onChange={(e) => setF({ ...f, current_password: e.target.value })} /></Field>
        <Field label="New password" hint="10+ characters, 3 of: lowercase, uppercase, digits, symbols"><input className="input" type="password" autoComplete="new-password" value={f.new_password} onChange={(e) => setF({ ...f, new_password: e.target.value })} /></Field>
        <button className="btn primary" disabled={busy} onClick={() => run(() => api("/api/auth/change-password", { method: "POST", body: f }), "Password changed. Other sessions were signed out.").then((r) => { sessionStorage.setItem("oak_token", r.token); setF({ current_password: "", new_password: "" }); })}><CheckCircle2 /> Update</button></div></Card>
    </div>
  );
}

export default function SettingsPage() {
  const { can } = useApp();
  const { tab = "connections" } = useParams();
  const nav = useNavigate();
  const tabs = [{ key: "connections", label: "Connections" }, { key: "site", label: "Site & data" }, ...(can("manage_users") ? [{ key: "users", label: "Users" }, { key: "tokens", label: "API tokens" }] : []), { key: "account", label: "My account" }];
  return (
    <>
      <PageHead title="Settings" sub="Admin-controlled access. Secrets stay on the server." />
      <Tabs value={tab} onChange={(t) => nav(`/settings/${t}`)} tabs={tabs} />
      {tab === "connections" && <Connections />}
      {tab === "site" && <Site />}
      {tab === "users" && <Users />}
      {tab === "tokens" && <Tokens />}
      {tab === "account" && <Account />}
    </>
  );
}

export { SERVICE_PROVIDER };
