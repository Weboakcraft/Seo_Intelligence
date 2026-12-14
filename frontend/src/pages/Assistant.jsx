import { useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { marked } from "marked";
import DOMPurify from "dompurify";
import { Download, MessageSquarePlus, Send, Trash2 } from "lucide-react";
import { api, download, fmt } from "../api";
import { Card, ErrorBox, NotConnected, PageHead, Spinner, useAction, useApi, useApp } from "../ui";

function render(md) {
  const html = DOMPurify.sanitize(marked.parse(md || ""));
  return html
    .replace(/\[(Verified:[^\]]*)\]/g, '<span class="tag-verified">[$1]</span>')
    .replace(/\[(Estimate:[^\]]*)\]/g, '<span class="tag-estimate">[$1]</span>')
    .replace(/\[(AI recommendation)\]/g, '<span class="tag-ai">[$1]</span>');
}

export default function Assistant() {
  const { can } = useApp();
  const [params] = useSearchParams();
  const list = useApi("/api/assistant/sessions");
  const [sid, setSid] = useState(null);
  const sess = useApi(sid ? `/api/assistant/sessions/${sid}` : null, [sid]);
  const [msgs, setMsgs] = useState([]);
  const [q, setQ] = useState(params.get("q") || "");
  const [sending, setSending] = useState(false);
  const [err, setErr] = useState(null);
  const [, run] = useAction();
  const end = useRef(null);
  useEffect(() => { if (sess.data) setMsgs(sess.data.messages); }, [sess.data]);
  useEffect(() => { end.current?.scrollIntoView({ behavior: "smooth" }); }, [msgs, sending]);

  const ask = async (text) => {
    const question = (text ?? q).trim();
    if (!question) return;
    setErr(null);
    setSending(true);
    try {
      let id = sid;
      if (!id) {
        const s = await api("/api/assistant/sessions", { method: "POST" });
        id = s.id;
        setSid(id);
      }
      setMsgs((m) => [...m, { role: "user", content: question, id: `tmp${Date.now()}` }]);
      setQ("");
      const r = await api(`/api/assistant/sessions/${id}/messages`, { method: "POST", body: { question } });
      setMsgs((m) => [...m, r]);
      list.reload();
    } catch (e) {
      setErr(e);
    } finally {
      setSending(false);
    }
  };

  return (
    <>
      <PageHead title="AI SEO Assistant" sub="Answers come from your connected data: audits, Search Console, GA4, rankings, competitors, backlinks, approvals and reports. Every claim is labelled Verified, Estimate or AI recommendation." />
      {list.data && list.data.claude_connected === false && <NotConnected reason="Claude API is not connected. Add the key in Settings → Connections and run the connection test." />}
      <div className="chat">
        <Card title="Conversations" right={<button className="btn xs" onClick={() => { setSid(null); setMsgs([]); }}><MessageSquarePlus size={13} /> New</button>}>
          <div className="stack" style={{ gap: 6 }}>
            {(list.data?.items || []).map((s) => (
              <div key={s.id} className={`cat-card ${sid === s.id ? "on" : ""}`} style={{ padding: "8px 10px" }} onClick={() => setSid(s.id)}>
                <div className="small ellipsis" style={{ fontWeight: 600 }}>{s.title}</div>
                <div className="tiny muted row nowrap">{fmt.date(s.created_at)} · {s.messages} msgs<div className="spacer" />
                  <Trash2 size={12} onClick={(e) => { e.stopPropagation(); run(() => api(`/api/assistant/sessions/${s.id}`, { method: "DELETE" })).then(() => { if (sid === s.id) { setSid(null); setMsgs([]); } list.reload(); }); }} /></div>
              </div>
            ))}
            {(list.data?.items || []).length === 0 && <div className="tiny muted">No conversations yet.</div>}
          </div>
        </Card>
        <Card title={sess.data?.title || "New conversation"} right={sid && <button className="btn xs" onClick={() => download(`/api/assistant/sessions/${sid}/export`, "ai-analysis.md")}><Download size={13} /> Download analysis</button>}>
          <div className="msgs">
            {msgs.length === 0 && (
              <div className="stack">
                <div className="muted small">Try one of these:</div>
                <div className="row">{(list.data?.quick_prompts || []).map((p) => <button key={p} className="btn sm" disabled={sending || !can("use_ai")} onClick={() => ask(p)}>{p}</button>)}</div>
              </div>
            )}
            {msgs.map((m) => (
              <div key={m.id} className={`msg ${m.role}`}>
                {m.role === "assistant" ? <div className="md small" dangerouslySetInnerHTML={{ __html: render(m.content) }} /> : <div className="small">{m.content}</div>}
                {m.sources?.length > 0 && <div className="tiny faint" style={{ marginTop: 6 }}>Data used: {m.sources.join(", ")}</div>}
              </div>
            ))}
            {sending && <div className="msg assistant row"><Spinner /> <span className="small muted">Analysing your data…</span></div>}
            <div ref={end} />
          </div>
          {err && <ErrorBox error={err} />}
          <form className="row nowrap" style={{ marginTop: 14 }} onSubmit={(e) => { e.preventDefault(); ask(); }}>
            <textarea className="textarea" rows={2} style={{ minHeight: 48 }} value={q} onChange={(e) => setQ(e.target.value)} placeholder="Ask anything about oakcraft.in's SEO…"
              onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); ask(); } }} disabled={!can("use_ai")} />
            <button className="btn primary" disabled={sending || !q.trim() || !can("use_ai")} type="submit"><Send /></button>
          </form>
        </Card>
      </div>
    </>
  );
}
