import { useState } from "react";
import { fmt } from "../api";
import { ChartBox, Gauge, bandOf } from "../charts";
import { Card, DataTable, ErrorBox, Loading, PageHead, Sev, Tabs, Url, useApi, useApp } from "../ui";

const TABS = [["overview", "Overview"], ["sitemaps", "Sitemaps"], ["robots", "Robots.txt"], ["canonicals", "Canonicals"], ["redirects", "Redirects"],
  ["schema", "Schema"], ["cwv", "Core Web Vitals"], ["mobile", "Mobile & JS"], ["indexing", "Indexing"], ["duplicates", "Duplicate URLs"], ["links", "Internal links"]];

export default function Technical() {
  const { theme } = useApp();
  const { data, error, loading, reload } = useApi("/api/technical");
  const [tab, setTab] = useState("overview");
  if (loading && !data) return <Loading />;
  if (error) return <ErrorBox error={error} onRetry={reload} />;
  if (!data?.available) return <><PageHead title="Technical SEO Centre" /><Card><div className="empty">{data?.reason}</div></Card></>;
  const t = data.data || {};
  const cats = Array.from(new Set(data.history.flatMap((h) => Object.keys(h.by_category))));
  return (
    <>
      <PageHead title="Technical SEO Centre" sub={`From site audit #${data.audit_id} · ${fmt.dt(data.finished_at)}. All technical changes go through the Approval Centre (robots, sitemap, canonical and redirect changes are high-risk).`} />
      <Tabs value={tab} onChange={setTab} tabs={TABS.map(([k, l]) => ({ key: k, label: l }))} />
      {tab === "overview" && (
        <>
          <div className="grid g-1-2">
            <Card title="Technical SEO score">
              <div className="row" style={{ justifyContent: "center" }}><Gauge value={data.technical_score} size={170} /></div>
              <div className="small muted" style={{ textAlign: "center" }}>{bandOf(data.technical_score)?.label}</div>
            </Card>
            <Card title="Technical issue history">
              <ChartBox theme={theme} type="bar" stacked height={230} labels={data.history.map((h) => fmt.date(h.day))}
                datasets={cats.map((c) => ({ label: c, data: data.history.map((h) => h.by_category[c] || 0) }))} />
            </Card>
          </div>
          <div className="grid g4">
            {[["HTML pages", t.html_pages], ["Indexable", t.indexable_pages], ["Blocked by robots", t.blocked_by_robots], ["Redirecting URLs", (t.redirects || []).length]].map(([l, v]) => (
              <div key={l} className="card kpi" style={{ minHeight: 96 }}><div className="kpi-label">{l}</div><div className="kpi-value">{v ?? 0}</div></div>))}
          </div>
          <div className="grid g2">
            <Card title="Crawl budget recommendations"><ul className="small">{(t.crawl_budget_recommendations || []).map((r, i) => <li key={i}>{r}</li>)}</ul></Card>
            <Card title="HTTP status codes">
              <ChartBox theme={theme} type="bar" height={200} legend={false} labels={Object.keys(t.status_codes || {})} datasets={[{ label: "URLs", data: Object.values(t.status_codes || {}) }]} />
            </Card>
          </div>
          <Card title="Technical issues">
            <DataTable rows={data.issues} columns={[{ key: "name", label: "Issue" }, { key: "category", label: "Area" }, { key: "severity", label: "Severity", render: (r) => <Sev s={r.severity} /> }, { key: "count", label: "URLs", num: true }, { key: "solution", label: "Fix", render: (r) => <span className="small">{r.solution}</span> }]} />
          </Card>
        </>
      )}
      {tab === "sitemaps" && (
        <Card title={`XML sitemaps · ${t.sitemaps?.url_count || 0} URLs listed · ${t.sitemaps?.not_crawled || 0} not crawled (limit)`}>
          <DataTable rows={t.sitemaps?.files || []} columns={[{ key: "url", label: "Sitemap", render: (r) => <Url href={r.url} short={false} /> }, { key: "type", label: "Type" }, { key: "status", label: "HTTP", num: true }, { key: "url_count", label: "Entries", num: true }, { key: "error", label: "Error", render: (r) => r.error ? <span style={{ color: "var(--red)" }} className="small">{r.error}</span> : "—" }]} />
        </Card>
      )}
      {tab === "robots" && (
        <Card title={`robots.txt · HTTP ${t.robots?.status} · ${t.robots?.disallow_count || 0} disallow rules`}>
          {t.robots?.googlebot_blocked_home && <div className="notice danger">Googlebot is blocked from the home page!</div>}
          <div className="small muted">Sitemap lines: {(t.robots?.sitemaps || []).join(", ") || "none"}</div>
          <pre className="mono small" style={{ background: "var(--card-2)", padding: 14, borderRadius: 10, maxHeight: 460, overflow: "auto", whiteSpace: "pre-wrap" }}>{t.robots?.content || "(empty)"}</pre>
          <div className="tiny faint">Read-only. Changes to robots.txt are critical-risk and only possible through an approved, separately confirmed proposal applied manually in Shopify.</div>
        </Card>
      )}
      {tab === "canonicals" && (
        <Card title="Canonical validation">
          <div className="grid g4">{Object.entries(t.canonicals || {}).map(([k, v]) => <div key={k} className="card flat kpi" style={{ minHeight: 90 }}><div className="kpi-label">{k}</div><div className="kpi-value">{v}</div></div>)}</div>
          <div className="small muted" style={{ marginTop: 10 }}>self = page canonicalises to itself · other = points to another URL (normal for variants) · missing / multiple need attention. See Site Audit → Indexability for URLs.</div>
        </Card>
      )}
      {tab === "redirects" && (
        <Card title={`Redirect monitoring (${(t.redirects || []).length})`}>
          <DataTable rows={t.redirects || []} columns={[{ key: "url", label: "URL", render: (r) => <Url href={r.url} /> }, { key: "hops", label: "Hops", num: true }, { key: "final_url", label: "Final", render: (r) => <Url href={r.final_url} /> }, { key: "chain", label: "Chain", render: (r) => <span className="tiny mono">{(r.chain || []).map(([u, s]) => s).join(" → ")}</span> }]} />
        </Card>
      )}
      {tab === "schema" && (
        <Card title="Structured data coverage by page type">
          <DataTable search={false} rows={Object.entries(t.schema_coverage || {}).map(([type, m]) => ({ id: type, type, total: t.page_types?.[type], types: Object.entries(m).map(([k, v]) => `${k}: ${v}`).join(" · ") }))}
            columns={[{ key: "type", label: "Page type" }, { key: "total", label: "Pages", num: true }, { key: "types", label: "Schema types found (pages)" }]} />
          <div className="small muted" style={{ marginTop: 8 }}>Validation errors (invalid JSON-LD, missing Product fields, missing Organization/Breadcrumb) are listed under Site Audit → Structured Data.</div>
        </Card>
      )}
      {tab === "cwv" && (
        <Card title="Core Web Vitals & PageSpeed (Google PageSpeed Insights)">
          {!(data.pagespeed || []).length ? <div className="na-panel">PageSpeed Insights is not connected, so speed and Core Web Vitals were not measured in the latest audit.</div> : (
            <DataTable search={false} rows={data.pagespeed.map((r, i) => ({ id: i, ...r }))} columns={[
              { key: "url", label: "URL", render: (r) => <Url href={r.url} /> }, { key: "strategy", label: "Device" },
              { key: "performance", label: "Perf", num: true }, { key: "seo", label: "SEO", num: true }, { key: "accessibility", label: "A11y", num: true },
              { key: "lcp", label: "LCP field p75", num: true, render: (r) => r.field?.page?.lcp_ms?.p75 ?? "—" }, { key: "inp", label: "INP field p75", num: true, render: (r) => r.field?.page?.inp_ms?.p75 ?? "—" },
              { key: "cls", label: "CLS field p75", num: true, render: (r) => r.field?.page?.cls?.p75 ?? "—" }, { key: "lab", label: "Lab LCP ms", num: true, render: (r) => r.lab?.lcp_ms ?? "—" }]} />
          )}
        </Card>
      )}
      {tab === "mobile" && (
        <Card title="Mobile SEO & JavaScript rendering">
          <p>Viewport meta tag present on <b>{t.viewport_coverage?.with}</b> of <b>{t.viewport_coverage?.total}</b> HTML pages.</p>
          <p>Pages whose raw HTML has very little text but many scripts (possible JavaScript-dependent content): <b>{t.js_rendering_suspects}</b>. Confirm with Search Console → URL Inspection → View crawled page.</p>
          <div className="tiny faint">Google retired the Mobile Usability report and API; mobile checks here come from the crawl and PageSpeed (mobile) audits.</div>
        </Card>
      )}
      {tab === "indexing" && (
        <Card title={`Index coverage — Google URL Inspection (${data.url_inspection?.indexed ?? 0} of ${data.url_inspection?.inspected ?? 0} inspected URLs indexed)`}>
          {!data.url_inspection?.inspected ? <div className="na-panel">Search Console is not connected, so Google's index status was not checked.</div> : (
            <DataTable rows={(data.url_inspection.results || []).map((r, i) => ({ id: i, ...r }))} columns={[{ key: "url", label: "URL", render: (r) => <Url href={r.url} /> }, { key: "verdict", label: "Verdict" }, { key: "coverage_state", label: "Coverage" }, { key: "last_crawl_time", label: "Last crawl", render: (r) => fmt.date(r.last_crawl_time) }, { key: "google_canonical", label: "Google canonical", render: (r) => <Url href={r.google_canonical} /> }]} />
          )}
        </Card>
      )}
      {tab === "duplicates" && (
        <Card title="Duplicate URL detection">
          <p className="small">Internal links to /collections/…/products/… duplicates: <b>{t.nested_product_links}</b> · parameter URLs linked: <b>{t.parameter_links}</b></p>
          <DataTable rows={(t.duplicate_urls || []).map((d, i) => ({ id: i, ...d, n: d.variants.length }))} columns={[{ key: "path", label: "Path" }, { key: "n", label: "Variants", num: true }, { key: "variants", label: "URLs", render: (r) => <div className="tiny mono">{r.variants.slice(0, 5).map((v) => <div key={v}>{v}</div>)}</div> }]} />
        </Card>
      )}
      {tab === "links" && (
        <div className="grid g2">
          <Card title="Click depth distribution">
            <ChartBox theme={theme} type="bar" legend={false} height={220} labels={Object.keys(t.depth || {})} datasets={[{ label: "Pages", data: Object.values(t.depth || {}) }]} />
          </Card>
          <Card title="Most linked pages"><DataTable search={false} pageSize={10} rows={t.top_linked || []} columns={[{ key: "url", label: "URL", render: (r) => <Url href={r.url} /> }, { key: "inlinks", label: "Inlinks", num: true }]} /></Card>
          <Card title="Weakly linked pages (≤ 1 internal link)" className="span2"><DataTable pageSize={15} rows={t.weakly_linked || []} columns={[{ key: "url", label: "URL", render: (r) => <Url href={r.url} /> }, { key: "inlinks", label: "Inlinks", num: true }]} /></Card>
        </div>
      )}
    </>
  );
}
