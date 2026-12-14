import { useEffect, useState } from "react";
import { NavLink, useLocation, useNavigate } from "react-router-dom";
import {
  Activity, BarChart3, Bell, Bot, CheckSquare, ClipboardCheck, Cpu, FileText, Gauge as GaugeIcon, Globe2, KeyRound,
  LayoutDashboard, Link2, ListChecks, LogOut, MapPin, Menu, Moon, PenTool, Search, Settings, ShieldCheck, Sun, Swords,
  TrendingUp, Wand2,
} from "lucide-react";
import { api, fmt } from "./api";
import { useApp, useInterval } from "./ui";

const NAV = [
  { group: "Overview", items: [
    { to: "/", label: "Dashboard", icon: LayoutDashboard, end: true },
    { to: "/approvals", label: "Approval Centre", icon: ClipboardCheck, badge: "pending" },
    { to: "/actions", label: "Action Plan", icon: CheckSquare },
    { to: "/assistant", label: "AI Assistant", icon: Bot },
  ] },
  { group: "Audit & Technical", items: [
    { to: "/audit", label: "Site Audit", icon: ShieldCheck },
    { to: "/technical", label: "Technical SEO", icon: Cpu },
    { to: "/onpage", label: "On-Page Optimizer", icon: Wand2 },
  ] },
  { group: "Research", items: [
    { to: "/keywords", label: "Keywords", icon: KeyRound },
    { to: "/rankings", label: "Rank Tracker", icon: TrendingUp },
    { to: "/competitors", label: "Competitors", icon: Swords },
    { to: "/backlinks", label: "Backlinks", icon: Link2 },
    { to: "/local", label: "Local SEO", icon: MapPin },
  ] },
  { group: "Performance & Content", items: [
    { to: "/analytics", label: "Search & Analytics", icon: BarChart3 },
    { to: "/content", label: "Content Studio", icon: PenTool },
    { to: "/reports", label: "Reports", icon: FileText },
    { to: "/automation", label: "Automation", icon: Activity },
  ] },
  { group: "Admin", items: [
    { to: "/settings", label: "Settings", icon: Settings },
    { to: "/system", label: "System & Logs", icon: ListChecks },
  ] },
];

export default function Layout({ children }) {
  const { user, logout, theme, setTheme } = useApp();
  const [open, setOpen] = useState(false);
  const [alerts, setAlerts] = useState({ unread: 0, items: [] });
  const [showAlerts, setShowAlerts] = useState(false);
  const [pending, setPending] = useState(0);
  const [q, setQ] = useState("");
  const loc = useLocation();
  const nav = useNavigate();
  useEffect(() => setOpen(false), [loc.pathname]);
  const poll = () => {
    api("/api/alerts?limit=15").then(setAlerts).catch(() => {});
    api("/api/approvals?state=Pending").then((r) => setPending(r.counts?.Pending || 0)).catch(() => {});
  };
  useEffect(poll, [loc.pathname]);
  useInterval(poll, 60000);
  const initials = (user?.name || user?.email || "?").slice(0, 2).toUpperCase();

  const onSearch = (e) => {
    e.preventDefault();
    const s = q.trim();
    if (!s) return;
    if (/^https?:\/\//.test(s)) nav(`/onpage?url=${encodeURIComponent(s)}`);
    else if (/^chg-/i.test(s)) nav(`/approvals?q=${encodeURIComponent(s)}`);
    else nav(`/keywords?q=${encodeURIComponent(s)}`);
  };

  return (
    <div className="app">
      <aside className={`sidebar ${open ? "open" : ""}`} aria-label="Main navigation">
        <div className="brand">
          <div className="brand-mark">O</div>
          <div><div className="brand-name">OAKCRAFT</div><div className="brand-sub">SEO Intelligence AI</div></div>
        </div>
        <div className="site-pill">
          <span className="dot" />
          <div style={{ minWidth: 0 }}><div style={{ fontWeight: 600, fontSize: 13 }}>oakcraft.in</div><div className="tiny muted">Managed website · fixed</div></div>
          <Globe2 size={15} className="muted" style={{ marginLeft: "auto" }} />
        </div>
        {NAV.map((g) => (
          <div key={g.group}>
            <div className="nav-label">{g.group}</div>
            {g.items.map((it) => (
              <NavLink key={it.to} to={it.to} end={it.end} className={({ isActive }) => `nav-item ${isActive ? "active" : ""}`}>
                <it.icon /> {it.label}
                {it.badge === "pending" && pending > 0 && <span className="count">{pending}</span>}
              </NavLink>
            ))}
          </div>
        ))}
        <div className="spacer" />
        <button className="nav-item" style={{ background: "none", border: 0 }} onClick={logout}><LogOut /> Sign out</button>
      </aside>
      {open && <div className="overlay" style={{ zIndex: 54 }} onClick={() => setOpen(false)} />}
      <div className="main">
        <header className="topbar">
          <button className="icon-btn menu-btn" onClick={() => setOpen(true)} aria-label="Open menu"><Menu size={16} /></button>
          <form className="search" onSubmit={onSearch} role="search">
            <Search size={15} />
            <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search keywords, CHG-IDs or paste an oakcraft.in URL…" aria-label="Search" />
          </form>
          <div className="spacer" />
          <button className="icon-btn" onClick={() => setTheme(theme === "dark" ? "light" : "dark")} aria-label="Toggle theme">
            {theme === "dark" ? <Sun size={16} /> : <Moon size={16} />}
          </button>
          <div style={{ position: "relative" }}>
            <button className="icon-btn" onClick={() => setShowAlerts(!showAlerts)} aria-label="Notifications">
              <Bell size={16} />{alerts.unread > 0 && <span className="dot">{alerts.unread > 99 ? "99+" : alerts.unread}</span>}
            </button>
            {showAlerts && (
              <div className="dropdown">
                <div className="di row"><b>Notifications</b><div className="spacer" />
                  <button className="btn xs ghost" onClick={() => api("/api/alerts/read-all", { method: "POST" }).then(poll)}>Mark all read</button></div>
                {alerts.items.length === 0 && <div className="di muted">No alerts yet. Ranking, traffic and indexing alerts appear here.</div>}
                {alerts.items.map((a) => (
                  <div key={a.id} className="di" style={{ opacity: a.read ? 0.6 : 1 }}>
                    <div className="row nowrap" style={{ gap: 8 }}><span className={`chip ${a.severity}`}>{a.kind.replaceAll("_", " ")}</span><span className="tiny muted">{fmt.ago(a.ts)}</span></div>
                    <div style={{ marginTop: 4 }}>{a.title}</div>
                  </div>
                ))}
              </div>
            )}
          </div>
          <div className="user-chip" onClick={() => nav("/settings/account")} title="Account">
            <div className="avatar">{initials}</div>
            <div style={{ lineHeight: 1.15 }}><div style={{ fontWeight: 600, fontSize: 13 }}>{user?.name || user?.email}</div><div className="tiny muted">{user?.role}</div></div>
          </div>
        </header>
        <main className="content">{children}</main>
      </div>
    </div>
  );
}

export { GaugeIcon };
