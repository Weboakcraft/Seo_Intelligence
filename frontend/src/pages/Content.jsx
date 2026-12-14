import { useEffect, useState } from "react";
import DOMPurify from "dompurify";
import { Download, GitCompare, PenTool, Save, Send, Sparkles, Wand2 } from "lucide-react";
import { api, download, fmt } from "../api";
import { Card, DataTable, ErrorBox, Field, Loading, Modal, NotConnected, PageHead, StateBadge, Tabs, Url, useAction, useApi, useApp } from "../ui";

function Counter({ v, min, max }) {
  const n = (v || "").length;
  return <span className={`tiny mono ${n < min || n > max ? "tag-estimate" : "tag-verified"}`}>{n} chars</span>;
}

function Editor({ id, onChanged }) {
  const { can } = useApp();
  const [ver, setVer] = useState(null);
  const { data, error, loading, reload, setData } = useApi(`/api/content/${id}${ver ? `?version=${ver}` : ""}`, [id, ver]);
  const [draft, setDraft] = useState(null);
  const [tab, setTab] = useState("preview");
  const [busy, run] = useAction();
  const [instr, setInstr] = useState("");
  const [cmp, setCmp] = useState(null);
  const [target, setTarget] = useState("");
  useEffect(() => { if (data) { setDraft(structuredClone(data.output)); setTarget(data.source_url || ""); } }, [data]);
  if (loading && !data) return <Loading />;
  if (error) return <ErrorBox error={error} />;
  if (!draft) return null;
  const o = draft;
  const set = (k, v) => setDraft({ ...o, [k]: v });
  const viewingOld = data.viewing_version && data.viewing_version !== data.current_version;
  const after = (r) => { setData(r); setVer(null); onChanged(); };
  return (
    <div className="stack">
      <div className="row">
        <div style={{ flex: 1, minWidth: 0 }}>
          <div className="tiny muted">{data.content_type.replace("_", " ")} · created by {data.created_by} · {fmt.dt(data.created_at)}</div>
          <h2 style={{ fontSize: 18 }}>{o.h1 || data.topic}</h2>
        </div>
        <StateBadge s={data.status === "approval_requested" ? "Pending" : data.status} label={data.status.replace("_", " ")} />
        <select className="select" style={{ width: 150 }} value={ver || data.current_version} onChange={(e) => setVer(+e.target.value === data.current_version ? null : +e.target.value)} aria-label="Version">
          {data.versions.map((v) => <option key={v.version} value={v.version}>v{v.version} · {v.action}</option>)}
        </select>
        {data.versions.length > 1 && <button className="btn sm" onClick={() => run(() => api(`/api/content/${id}/compare?v1=${data.versions.at(-2).version}&v2=${data.current_version}`)).then(setCmp)}><GitCompare /> Compare</button>}
      </div>
      {viewingOld && <div className="notice info small">Viewing an older version (read-only). Switch back to the latest version to edit.</div>}
      {data.warnings?.length > 0 && <div className="notice warn small"><b>Quality checks:</b><ul style={{ margin: "4px 0 0", paddingLeft: 18 }}>{data.warnings.map((w, i) => <li key={i}>{w}</li>)}</ul></div>}
      <div className="grid g2">
        <Field label={<>SEO title <Counter v={o.seo_title} min={30} max={60} /></>}><input className="input" value={o.seo_title || ""} disabled={viewingOld} onChange={(e) => set("seo_title", e.target.value)} /></Field>
        <Field label="Target keyword"><input className="input" value={o.target_keyword || ""} disabled={viewingOld} onChange={(e) => set("target_keyword", e.target.value)} /></Field>
        <Field label={<>Meta description <Counter v={o.meta_description} min={120} max={160} /></>}><textarea className="textarea" rows={2} value={o.meta_description || ""} disabled={viewingOld} onChange={(e) => set("meta_description", e.target.value)} /></Field>
        <div className="stack" style={{ gap: 8 }}>
          <Field label="H1"><input className="input" value={o.h1 || ""} disabled={viewingOld} onChange={(e) => set("h1", e.target.value)} /></Field>
          <div className="small"><span className="muted">Intent:</span> {o.search_intent || "—"} · <span className="muted">Slug:</span> <span className="mono">{o.slug || "—"}</span> · <span className="muted">Secondary:</span> {(o.secondary_keywords || []).join(", ") || "—"}</div>
        </div>
      </div>
      <Tabs value={tab} onChange={setTab} tabs={[{ key: "preview", label: "Preview" }, { key: "html", label: "Edit HTML" }, { key: "outline", label: "Outline" }, { key: "faqs", label: `FAQs (${(o.faqs || []).length})` },
        { key: "links", label: `Internal links (${(o.internal_links || []).length})` }, { key: "images", label: "Images & schema" }]} />
      {tab === "preview" && <div className="html-preview" dangerouslySetInnerHTML={{ __html: DOMPurify.sanitize(`<h1>${o.h1 || ""}</h1>${o.content_html || ""}`) }} />}
      {tab === "html" && <textarea className="textarea code" rows={22} value={o.content_html || ""} disabled={viewingOld} onChange={(e) => set("content_html", e.target.value)} />}
      {tab === "outline" && <ul>{(o.outline || []).map((s, i) => <li key={i}><b>H2:</b> {s.h2}<ul>{(s.h3 || []).map((h, j) => <li key={j} className="small">H3: {h}</li>)}</ul></li>)}</ul>}
      {tab === "faqs" && <div className="stack">{(o.faqs || []).map((f, i) => <div key={i} className="card flat"><b>{f.q}</b><div className="small">{f.a}</div></div>)}</div>}
      {tab === "links" && <DataTable search={false} rows={o.internal_links || []} columns={[{ key: "anchor", label: "Anchor" }, { key: "url", label: "URL", render: (l) => <Url href={l.url} /> }, { key: "reason", label: "Why" }]} />}
      {tab === "images" && <div className="grid g2">
        <Card title="Image suggestions" className="flat">{(o.image_suggestions || []).map((im, i) => <p key={i} className="small">{im.description}<br /><span className="muted">ALT:</span> “{im.alt_text}” <span className="faint">({im.placement})</span></p>)}</Card>
        <Card title="Schema recommendations" className="flat">{(o.schema_recommendations || []).map((s, i) => <p key={i} className="small"><b>{s.type}</b> — {s.reason}</p>)}
          {(o.notes_for_editor || []).length > 0 && <><h4>Notes for the editor</h4><ul className="small">{o.notes_for_editor.map((n, i) => <li key={i}>{n}</li>)}</ul></>}</Card></div>}
      {!viewingOld && (
        <Card className="flat">
          <div className="row">
            {can("manage_seo_data") && <button className="btn" disabled={busy} onClick={() => run(() => api(`/api/content/${id}`, { method: "PUT", body: { output: o, note: "edited" } }), "Draft saved as a new version.").then(after)}><Save /> Save draft</button>}
            {can("use_ai") && <><input className="input" style={{ flex: 1, minWidth: 220 }} placeholder="Rewrite instructions, e.g. 'shorter intro, add a comparison table'" value={instr} onChange={(e) => setInstr(e.target.value)} />
              <button className="btn purple" disabled={busy || instr.length < 3} onClick={() => run(() => api(`/api/content/${id}/rewrite`, { method: "POST", body: { instructions: instr } }), "Rewritten as a new version.").then((r) => { setInstr(""); after(r); })}><Wand2 /> Rewrite</button></>}
          </div>
          <hr />
          <div className="row">
            <input className="input" style={{ flex: 1, minWidth: 260 }} placeholder="Target URL on oakcraft.in (blank = new blog post URL)" value={target} onChange={(e) => setTarget(e.target.value)} />
            {can("manage_seo_data") && <button className="btn primary" disabled={busy} onClick={() => run(() => api(`/api/content/${id}/request-approval`, { method: "POST", body: { target_url: target } }), "Sent to the Approval Centre.").then(() => { reload(); onChanged(); })}><Send /> Request approval</button>}
            {["md", "html", "json"].map((f) => <button key={f} className="btn sm" onClick={() => download(`/api/content/${id}/download?fmt=${f}`, `content.${f}`)}><Download /> {f.toUpperCase()}</button>)}
          </div>
          <div className="tiny faint" style={{ marginTop: 8 }}>All content is saved as a draft. Publishing happens only through approved proposals.</div>
        </Card>
      )}
      <Modal open={!!cmp} onClose={() => setCmp(null)} title={cmp ? `Compare v${cmp.from} → v${cmp.to}` : ""} wide>
        {cmp && <div className="stack">
          {Object.entries(cmp.changed_fields).filter(([k]) => k !== "content_html").map(([k, v]) => (
            <div key={k}><div className="tiny muted">{k}</div><div className="dl-line del">{JSON.stringify(v.from)}</div><div className="dl-line add">{JSON.stringify(v.to)}</div></div>))}
          <div className="tiny muted">content_html diff</div>
          <div style={{ maxHeight: 400, overflow: "auto" }}>{cmp.content_diff.map((l, i) => <div key={i} className={`dl-line ${l.startsWith("+") && !l.startsWith("+++") ? "add" : l.startsWith("-") && !l.startsWith("---") ? "del" : ""}`}>{l}</div>)}</div>
        </div>}
      </Modal>
    </div>
  );
}

export default function Content() {
  const { can } = useApp();
  const list = useApi("/api/content");
  const [sel, setSel] = useState(null);
  const [f, setF] = useState({ content_type: "blog", topic: "", primary_keyword: "", secondary: "", audience: "", notes: "" });
  const [imp, setImp] = useState({ url: "", instructions: "" });
  const [busy, run] = useAction();
  const types = list.data?.types || {};
  return (
    <>
      <PageHead title="AI Content Studio" sub="Blogs, buying guides, product and category descriptions, landing pages, FAQs, meta tags, ALT text and local pages — with keyword-stuffing and unconfirmed-claim checks. Everything is a versioned draft." />
      {list.data && !list.data.claude_connected && <NotConnected reason="Claude API is not connected — content generation needs it. Existing drafts can still be edited." />}
      <div className="grid" style={{ gridTemplateColumns: "minmax(300px, 380px) minmax(0, 1fr)" }}>
        <div className="stack">
          {can("use_ai") && (
            <Card title={<span className="row nowrap" style={{ gap: 6 }}><Sparkles size={14} /> Generate</span>}>
              <div className="stack">
                <Field label="Content type"><select className="select" value={f.content_type} onChange={(e) => setF({ ...f, content_type: e.target.value })}>
                  {Object.entries(types).map(([k, v]) => <option key={k} value={k}>{k.replace("_", " ")} — {v.slice(0, 40)}</option>)}</select></Field>
                <Field label="Topic"><input className="input" value={f.topic} placeholder="How to choose an ergonomic office chair" onChange={(e) => setF({ ...f, topic: e.target.value })} /></Field>
                <Field label="Primary keyword"><input className="input" value={f.primary_keyword} onChange={(e) => setF({ ...f, primary_keyword: e.target.value })} /></Field>
                <Field label="Secondary keywords (comma separated)"><input className="input" value={f.secondary} onChange={(e) => setF({ ...f, secondary: e.target.value })} /></Field>
                <Field label="Notes / facts to use"><textarea className="textarea" rows={3} value={f.notes} onChange={(e) => setF({ ...f, notes: e.target.value })} /></Field>
                <button className="btn primary" disabled={busy || f.topic.length < 3} onClick={() => run(() => api("/api/content/generate", { method: "POST", body: { ...f, secondary: f.secondary.split(",").map((s) => s.trim()).filter(Boolean) } }), "Draft created.").then((r) => { list.reload(); setSel(r.id); })}>
                  {busy ? "Writing… (up to a minute)" : <><PenTool /> Generate draft</>}</button>
              </div>
            </Card>
          )}
          {can("use_ai") && (
            <Card title="Improve existing page">
              <div className="stack">
                <input className="input" placeholder="https://oakcraft.in/collections/…" value={imp.url} onChange={(e) => setImp({ ...imp, url: e.target.value })} />
                <input className="input" placeholder="Instructions (optional)" value={imp.instructions} onChange={(e) => setImp({ ...imp, instructions: e.target.value })} />
                <button className="btn" disabled={busy || !imp.url} onClick={() => run(() => api("/api/content/improve", { method: "POST", body: imp }), "Improved draft created.").then((r) => { list.reload(); setSel(r.id); })}><Wand2 /> Improve content</button>
              </div>
            </Card>
          )}
          <Card title="Drafts">
            {(list.data?.items || []).length === 0 && <div className="empty small">No drafts yet.</div>}
            <div className="stack" style={{ gap: 6 }}>
              {(list.data?.items || []).map((c) => (
                <div key={c.id} className={`cat-card ${sel === c.id ? "on" : ""}`} style={{ padding: "10px 12px" }} onClick={() => setSel(c.id)}>
                  <div className="row nowrap"><b className="small ellipsis" style={{ flex: 1 }}>{c.output?.h1 || c.topic}</b><span className="tiny mono">v{c.current_version}</span></div>
                  <div className="tiny muted">{c.content_type.replace("_", " ")} · {c.status.replace("_", " ")} · {fmt.date(c.created_at)}</div>
                </div>
              ))}
            </div>
          </Card>
        </div>
        <Card>{sel ? <Editor id={sel} onChanged={list.reload} /> : <div className="empty">Select or generate a draft.</div>}</Card>
      </div>
    </>
  );
}
