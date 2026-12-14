/**
 * Oakcraft SEO Intelligence AI — Google Sheets mirror (Google Apps Script).
 *
 * Pulls a READ-ONLY feed from the backend into this spreadsheet every day so the team can filter,
 * chart and share SEO data in Google Sheets. It never changes anything on oakcraft.in.
 *
 * Setup (once):
 *  1. Create a Google Sheet (owned by marketing@oakcraft.in) → Extensions → Apps Script → paste this file
 *     and appsscript.json.
 *  2. In the app: Settings → API tokens → "Create read-only token". Copy it.
 *  3. Apps Script → Project Settings → Script properties: add
 *        BACKEND_URL = https://api.your-domain   (no trailing slash)
 *        API_TOKEN   = oak_xxx…                   (the read-only token)
 *        ALERT_EMAIL = marketing@oakcraft.in       (optional — emailed if the backend is unreachable)
 *  4. Run `installDailyTrigger` once and approve the permissions.
 */

const TABS = {
  summary: "Summary",
  audits: "Audit history",
  keywords: "Keywords",
  actions: "Action plan",
  approvals: "Approvals",
};

function props_() {
  const p = PropertiesService.getScriptProperties();
  const url = p.getProperty("BACKEND_URL");
  const token = p.getProperty("API_TOKEN");
  if (!url || !token) throw new Error("Set BACKEND_URL and API_TOKEN in Script properties.");
  return { url: url.replace(/\/$/, ""), token, alert: p.getProperty("ALERT_EMAIL") };
}

function fetchJson_(path) {
  const { url, token } = props_();
  const res = UrlFetchApp.fetch(url + path, {
    headers: { Authorization: "Bearer " + token },
    muteHttpExceptions: true,
  });
  const code = res.getResponseCode();
  if (code !== 200) throw new Error("Backend returned HTTP " + code + ": " + res.getContentText().slice(0, 300));
  return JSON.parse(res.getContentText());
}

function writeTab_(name, header, rows) {
  const ss = SpreadsheetApp.getActive();
  const sh = ss.getSheetByName(name) || ss.insertSheet(name);
  sh.clearContents();
  const data = [header].concat(rows.length ? rows : [header.map(() => "")]);
  sh.getRange(1, 1, data.length, header.length).setValues(data);
  sh.getRange(1, 1, 1, header.length).setFontWeight("bold").setBackground("#161A22").setFontColor("#FFFFFF");
  sh.setFrozenRows(1);
}

function syncFromBackend() {
  let feed;
  try {
    feed = fetchJson_("/api/export/sheet-feed");
  } catch (e) {
    const { alert } = props_();
    if (alert) MailApp.sendEmail(alert, "Oakcraft SEO Intelligence: Sheets sync failed", String(e));
    throw e;
  }
  const a = feed.audit || {};
  writeTab_(TABS.summary, ["Field", "Value"], [
    ["Synced at", new Date()],
    ["Feed generated", feed.generated_at],
    ["Latest audit", a.id ? "#" + a.id + " · " + a.finished_at : "none"],
    ["SEO health (overall)", a.overall != null ? a.overall : ""],
    ["Technical score", a.technical != null ? a.technical : ""],
    ["URLs crawled", a.pages != null ? a.pages : ""],
    ["Issues — critical / high / medium / low", a.by_severity ? [a.by_severity.critical || 0, a.by_severity.high || 0, a.by_severity.medium || 0, a.by_severity.low || 0].join(" / ") : ""],
    ["Note", "Volume / difficulty are DataForSEO estimates. GSC positions are verified Google data."],
  ]);
  writeTab_(TABS.audits, ["Audit", "Finished", "Overall", "Technical"],
    (feed.audit_history || []).map((r) => [r.id, r.finished_at, r.overall, r.technical]));
  writeTab_(TABS.keywords, ["Keyword", "Volume (estimate)", "Difficulty (estimate)", "GSC position", "SERP position", "Opportunity", "Tracked", "Target URL"],
    (feed.keywords || []).map((k) => [k.keyword, k.volume_estimate, k.difficulty_estimate, k.gsc_position, k.serp_position, k.opportunity, k.tracked, k.target_url]));
  writeTab_(TABS.actions, ["Task", "Priority", "Status", "Category", "Problem", "Action"],
    (feed.actions || []).map((t) => [t.task, t.priority, t.status, t.category, t.problem, t.action]));
  writeTab_(TABS.approvals, ["Change ID", "Type", "URL", "State", "Approval", "Implementation", "Risk", "Created"],
    (feed.approvals || []).map((c) => [c.id, c.type, c.url, c.state, c.approval, c.implementation, c.risk, c.created]));
}

function installDailyTrigger() {
  ScriptApp.getProjectTriggers().forEach((t) => {
    if (t.getHandlerFunction() === "syncFromBackend") ScriptApp.deleteTrigger(t);
  });
  ScriptApp.newTrigger("syncFromBackend").timeBased().everyDays(1).atHour(9).inTimezone("Asia/Kolkata").create();
  syncFromBackend();
}

function onOpen() {
  SpreadsheetApp.getUi().createMenu("Oakcraft SEO").addItem("Sync now", "syncFromBackend").addToUi();
}
