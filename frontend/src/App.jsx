import { lazy, Suspense, useCallback, useEffect, useMemo, useState } from "react";
import { HashRouter, Navigate, Route, Routes } from "react-router-dom";
import { api, setToken, setUnauthorizedHandler } from "./api";
import Layout from "./Layout";
import Login from "./pages/Login";
import { AppCtx, Loading, Toasts, useToasts } from "./ui";

const Dashboard = lazy(() => import("./pages/Dashboard"));
const Audit = lazy(() => import("./pages/Audit"));
const Approvals = lazy(() => import("./pages/Approvals"));
const Keywords = lazy(() => import("./pages/Keywords"));
const Rankings = lazy(() => import("./pages/Rankings"));
const Competitors = lazy(() => import("./pages/Competitors"));
const Backlinks = lazy(() => import("./pages/Backlinks"));
const Content = lazy(() => import("./pages/Content"));
const OnPage = lazy(() => import("./pages/OnPage"));
const Technical = lazy(() => import("./pages/Technical"));
const Local = lazy(() => import("./pages/Local"));
const Analytics = lazy(() => import("./pages/Analytics"));
const Assistant = lazy(() => import("./pages/Assistant"));
const Actions = lazy(() => import("./pages/Actions"));
const Reports = lazy(() => import("./pages/Reports"));
const Automation = lazy(() => import("./pages/Automation"));
const SettingsPage = lazy(() => import("./pages/Settings"));
const System = lazy(() => import("./pages/System"));

function readTheme() {
  try { return localStorage.getItem("oak_theme") || "dark"; } catch { return "dark"; }
}

export default function App() {
  const [me, setMe] = useState(undefined);
  const [theme, setThemeState] = useState(readTheme);
  const { toasts, push } = useToasts();

  useEffect(() => { document.documentElement.dataset.theme = theme; }, [theme]);
  const setTheme = (t) => { setThemeState(t); try { localStorage.setItem("oak_theme", t); } catch { /* ignore */ } };

  const loadMe = useCallback(() => api("/api/auth/me").then(setMe).catch(() => setMe(null)), []);
  useEffect(() => { setUnauthorizedHandler(() => setMe(null)); loadMe(); }, [loadMe]);
  const logout = () => { setToken(null); setMe(null); };

  const ctx = useMemo(() => ({
    user: me?.user, permissions: new Set(me?.permissions || []), can: (p) => (me?.permissions || []).includes(p),
    toast: push, logout, theme, setTheme, reloadMe: loadMe, site: me?.site,
  }), [me, push, theme, loadMe]);

  if (me === undefined) return <Loading label="Starting…" />;
  return (
    <AppCtx.Provider value={ctx}>
      <HashRouter>
        {!me ? (
          <Routes><Route path="*" element={<Login onLogin={loadMe} />} /></Routes>
        ) : (
          <Layout>
            <Suspense fallback={<Loading />}>
              <Routes>
                <Route path="/" element={<Dashboard />} />
                <Route path="/audit" element={<Audit />} />
                <Route path="/approvals" element={<Approvals />} />
                <Route path="/keywords" element={<Keywords />} />
                <Route path="/rankings" element={<Rankings />} />
                <Route path="/competitors" element={<Competitors />} />
                <Route path="/backlinks" element={<Backlinks />} />
                <Route path="/content" element={<Content />} />
                <Route path="/onpage" element={<OnPage />} />
                <Route path="/technical" element={<Technical />} />
                <Route path="/local" element={<Local />} />
                <Route path="/analytics" element={<Analytics />} />
                <Route path="/assistant" element={<Assistant />} />
                <Route path="/actions" element={<Actions />} />
                <Route path="/reports" element={<Reports />} />
                <Route path="/automation" element={<Automation />} />
                <Route path="/settings" element={<SettingsPage />} />
                <Route path="/settings/:tab" element={<SettingsPage />} />
                <Route path="/system" element={<System />} />
                <Route path="*" element={<Navigate to="/" replace />} />
              </Routes>
            </Suspense>
          </Layout>
        )}
      </HashRouter>
      <Toasts toasts={toasts} />
    </AppCtx.Provider>
  );
}
