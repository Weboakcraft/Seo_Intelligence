// Thin API client. The session token lives in sessionStorage (cleared when the tab closes).
// No API keys or secrets are ever stored or used in the frontend.
const cfg = (typeof window !== "undefined" && window.OAKCRAFT_CONFIG) || {};
export const API_BASE = (cfg.API_BASE || "").replace(/\/$/, "");

const store = {
  get(k) { try { return sessionStorage.getItem(k); } catch { return null; } },
  set(k, v) { try { v == null ? sessionStorage.removeItem(k) : sessionStorage.setItem(k, v); } catch { /* private mode */ } },
};

export function getToken() { return store.get("oak_token"); }
export function setToken(t) { store.set("oak_token", t); }

export class ApiError extends Error {
  constructor(message, status, code, detail) {
    super(message);
    this.status = status;
    this.code = code;
    this.detail = detail;
  }
}

let onUnauthorized = () => {};
export function setUnauthorizedHandler(fn) { onUnauthorized = fn; }

export async function api(path, { method = "GET", body, raw = false, signal } = {}) {
  const headers = { Accept: "application/json" };
  const t = getToken();
  if (t) headers.Authorization = `Bearer ${t}`;
  if (body !== undefined) headers["Content-Type"] = "application/json";
  let res;
  try {
    res = await fetch(`${API_BASE}${path}`, { method, headers, body: body !== undefined ? JSON.stringify(body) : undefined, signal });
  } catch (e) {
    if (e.name === "AbortError") throw e;
    throw new ApiError(`Cannot reach the backend at ${API_BASE || "(API_BASE not set)"}. Check config.js and that the API is running.`, 0, "network");
  }
  if (raw) {
    if (!res.ok) throw await toError(res);
    return res;
  }
  if (res.status === 401 && path !== "/api/auth/login") {
    setToken(null);
    onUnauthorized();
  }
  if (!res.ok) throw await toError(res);
  const ct = res.headers.get("content-type") || "";
  return ct.includes("json") ? res.json() : res.text();
}

async function toError(res) {
  let j = {};
  try { j = await res.json(); } catch { /* not json */ }
  return new ApiError(j.error || `Request failed (${res.status})`, res.status, j.code, j.detail);
}

// Authenticated file download (PDF / XLSX / CSV / Markdown).
export async function download(path, fallbackName) {
  const res = await api(path, { raw: true });
  const cd = res.headers.get("content-disposition") || "";
  const m = cd.match(/filename="?([^"]+)"?/);
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = m ? m[1] : fallbackName;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 4000);
}

export async function openBlob(path) {
  const res = await api(path, { raw: true });
  const blob = await res.blob();
  window.open(URL.createObjectURL(blob), "_blank", "noopener");
}

export const fmt = {
  n(v, d = 0) {
    if (v === null || v === undefined || v === "") return "—";
    if (typeof v !== "number") return String(v);
    if (Math.abs(v) >= 1e6) return (v / 1e6).toFixed(1).replace(/\.0$/, "") + "M";
    if (Math.abs(v) >= 1e4) return (v / 1e3).toFixed(1).replace(/\.0$/, "") + "K";
    return v.toLocaleString("en-IN", { maximumFractionDigits: d });
  },
  full(v, d = 0) { return v === null || v === undefined ? "—" : Number(v).toLocaleString("en-IN", { maximumFractionDigits: d }); },
  pct(v, d = 1) { return v === null || v === undefined ? "—" : `${Number(v).toFixed(d)}%`; },
  date(s) { if (!s) return "—"; const d = new Date(s); return d.toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric" }); },
  dt(s) { if (!s) return "—"; const d = new Date(s); return d.toLocaleString("en-IN", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" }); },
  ago(s) {
    if (!s) return "never";
    const sec = (Date.now() - new Date(s).getTime()) / 1000;
    if (sec < 60) return "just now";
    if (sec < 3600) return `${Math.floor(sec / 60)} min ago`;
    if (sec < 86400) return `${Math.floor(sec / 3600)} h ago`;
    return `${Math.floor(sec / 86400)} d ago`;
  },
  short(url) { try { const u = new URL(url); return u.pathname + u.search || "/"; } catch { return url; } },
};
