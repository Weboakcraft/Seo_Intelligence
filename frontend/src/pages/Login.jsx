import { useState } from "react";
import { Lock } from "lucide-react";
import { API_BASE, api, setToken } from "../api";
import { Field, Spinner } from "../ui";

export default function Login({ onLogin }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const submit = async (e) => {
    e.preventDefault();
    setBusy(true);
    setErr("");
    try {
      const r = await api("/api/auth/login", { method: "POST", body: { email, password } });
      setToken(r.token);
      onLogin();
    } catch (ex) {
      setErr(ex.message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="login-wrap">
      <div className="login-art">
        <div className="row"><div className="brand-mark">O</div><div><div className="brand-name">OAKCRAFT FURNITURE</div><div className="brand-sub" style={{ color: "#8a92a0" }}>SEO Intelligence AI</div></div></div>
        <div>
          <h1 style={{ fontSize: 38, lineHeight: 1.15, maxWidth: 520 }}>Your in-house SEO department for <span style={{ color: "#2dd4bf" }}>oakcraft.in</span></h1>
          <p style={{ color: "#a3aab6", maxWidth: 520, marginTop: 14 }}>
            Audits, keyword research, rank tracking, competitor intelligence and reports — with every website change waiting for your approval.
          </p>
        </div>
        <div style={{ color: "#5c6371", fontSize: 12 }}>Verified Google data · labelled estimates · no change without approval</div>
      </div>
      <div className="login-form">
        <form className="card login-card stack" onSubmit={submit}>
          <div className="row"><Lock size={18} className="muted" /><h2 style={{ fontSize: 18 }}>Sign in</h2></div>
          <Field label="Email"><input className="input" type="email" autoComplete="username" value={email} onChange={(e) => setEmail(e.target.value)} required /></Field>
          <Field label="Password"><input className="input" type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required /></Field>
          {err && <div className="notice danger small">{err}</div>}
          <button className="btn primary" disabled={busy} type="submit" style={{ justifyContent: "center" }}>{busy ? <Spinner /> : "Sign in"}</button>
          <div className="tiny faint">Backend: {API_BASE || "not configured (set API_BASE in config.js)"}</div>
        </form>
      </div>
    </div>
  );
}
