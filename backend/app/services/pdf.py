"""Branded PDF: OAKCRAFT FURNITURE — SEO PERFORMANCE & INTELLIGENCE REPORT.

Layout rules that keep the PDF clean: every table cell is a wrapping Paragraph, column widths always sum to the
frame width, header rows repeat on each page, long tables are chunked, and unavailable data is shown as a
labelled panel instead of empty charts."""
from __future__ import annotations

import io
from datetime import datetime
from pathlib import Path
from xml.sax.saxutils import escape

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from reportlab.lib import colors  # noqa: E402
from reportlab.lib.enums import TA_LEFT, TA_RIGHT  # noqa: E402
from reportlab.lib.pagesizes import A4  # noqa: E402
from reportlab.lib.styles import ParagraphStyle  # noqa: E402
from reportlab.lib.units import mm  # noqa: E402
from reportlab.pdfbase import pdfmetrics  # noqa: E402
from reportlab.pdfbase.ttfonts import TTFont  # noqa: E402
from reportlab.pdfgen import canvas as rl_canvas  # noqa: E402
from reportlab.platypus import (BaseDocTemplate, CondPageBreak, Frame, Image, KeepTogether, NextPageTemplate,  # noqa: E402
                                PageBreak, PageTemplate, Paragraph, Spacer, Table, TableStyle)
from reportlab.platypus.tableofcontents import TableOfContents  # noqa: E402

from .report_data import SECTIONS  # noqa: E402

FONT_DIR = Path(__file__).resolve().parent.parent / "assets" / "fonts"
_fonts_ready = False


def _fonts():
    global _fonts_ready
    if _fonts_ready:
        return
    for name, file in (("Fira", "FiraSans-Regular.ttf"), ("Fira-SemiBold", "FiraSans-SemiBold.ttf"),
                       ("Fira-Bold", "FiraSans-Bold.ttf"), ("Fira-Italic", "FiraSans-Italic.ttf")):
        pdfmetrics.registerFont(TTFont(name, str(FONT_DIR / file)))
    pdfmetrics.registerFontFamily("Fira", normal="Fira", bold="Fira-Bold", italic="Fira-Italic", boldItalic="Fira-Bold")
    _fonts_ready = True


INK = colors.HexColor("#161A22")
INK2 = colors.HexColor("#252B36")
OAK = colors.HexColor("#C0843A")
OAK_LIGHT = colors.HexColor("#F6EEE3")
TEAL = colors.HexColor("#0F9D8A")
MUTED = colors.HexColor("#6B7280")
LINE = colors.HexColor("#E4E0D8")
ZEBRA = colors.HexColor("#FAF8F5")
GREEN = colors.HexColor("#15803D")
RED = colors.HexColor("#B91C1C")
AMBER = colors.HexColor("#B45309")
SEV_COL = {"critical": colors.HexColor("#991B1B"), "high": colors.HexColor("#C2410C"),
           "medium": colors.HexColor("#B45309"), "low": colors.HexColor("#4B5563")}
MPL = {"ink": "#161A22", "oak": "#C0843A", "teal": "#0F9D8A", "muted": "#9CA3AF", "grid": "#E5E7EB",
       "series": ["#0F9D8A", "#C0843A", "#6366F1", "#E11D48", "#0EA5E9", "#84CC16"]}

PAGE_W, PAGE_H = A4
MARGIN = 18 * mm
FRAME_W = PAGE_W - 2 * MARGIN


def styles():
    _fonts()
    s = {
        "body": ParagraphStyle("body", fontName="Fira", fontSize=9.5, leading=13.5, textColor=INK),
        "small": ParagraphStyle("small", fontName="Fira", fontSize=8, leading=10.5, textColor=MUTED),
        "cell": ParagraphStyle("cell", fontName="Fira", fontSize=7.8, leading=10, textColor=INK),
        "cellb": ParagraphStyle("cellb", fontName="Fira-SemiBold", fontSize=7.8, leading=10, textColor=INK),
        "cellr": ParagraphStyle("cellr", fontName="Fira", fontSize=7.8, leading=10, textColor=INK, alignment=TA_RIGHT),
        "th": ParagraphStyle("th", fontName="Fira-SemiBold", fontSize=7.8, leading=10, textColor=colors.white),
        "thr": ParagraphStyle("thr", fontName="Fira-SemiBold", fontSize=7.8, leading=10, textColor=colors.white, alignment=TA_RIGHT),
        "H1": ParagraphStyle("H1", fontName="Fira-Bold", fontSize=17, leading=21, textColor=INK, spaceAfter=3),
        "H2": ParagraphStyle("H2", fontName="Fira-SemiBold", fontSize=11.5, leading=15, textColor=INK, spaceBefore=8, spaceAfter=4),
        "source": ParagraphStyle("source", fontName="Fira-Italic", fontSize=7.8, leading=10, textColor=MUTED, spaceAfter=8),
        "bullet": ParagraphStyle("bullet", fontName="Fira", fontSize=9.5, leading=13.5, textColor=INK, leftIndent=12,
                                 bulletIndent=2, spaceAfter=3),
        "kpi_label": ParagraphStyle("kl", fontName="Fira", fontSize=7.5, leading=9, textColor=MUTED),
        "kpi_value": ParagraphStyle("kv", fontName="Fira-Bold", fontSize=15, leading=18, textColor=INK),
        "kpi_delta": ParagraphStyle("kd", fontName="Fira-SemiBold", fontSize=7.5, leading=9, textColor=MUTED),
        "toc0": ParagraphStyle("toc0", fontName="Fira", fontSize=10, leading=17, textColor=INK, leftIndent=0),
        "na": ParagraphStyle("na", fontName="Fira", fontSize=9, leading=12.5, textColor=colors.HexColor("#57534E")),
    }
    return s


def esc(v) -> str:
    if v is None:
        return "—"
    return escape(str(v))


def fmt(v, dec: int = 0) -> str:
    if v is None or v == "":
        return "—"
    if isinstance(v, bool):
        return "Yes" if v else "No"
    if isinstance(v, float):
        if abs(v) >= 100:
            return f"{v:,.0f}"
        if not v % 1:
            return f"{v:,.0f}"
        return f"{v:,.2f}" if abs(v) < 10 else f"{v:,.{dec or 1}f}"
    if isinstance(v, int):
        return f"{v:,}"
    return str(v)


# --------------------------------------------------------------------------------------------- canvas
class NumberedCanvas(rl_canvas.Canvas):
    meta: dict = {}

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self._saved = []

    def showPage(self):
        self._saved.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        total = len(self._saved)
        for state in self._saved:
            self.__dict__.update(state)
            if self._pageNumber > 1 or self.meta.get("watermark"):
                self._chrome(total) if self._pageNumber > 1 else self._mark()
            super().showPage()
        super().save()

    def _mark(self):
        self.saveState()
        self.setFillColor(colors.Color(0.95, 0.3, 0.3, alpha=0.35))
        self.setFont("Fira-Bold", 38)
        self.translate(PAGE_W / 2, PAGE_H / 2)
        self.rotate(35)
        self.drawCentredString(0, 0, self.meta["watermark"])
        self.restoreState()

    def _chrome(self, total: int):
        m = self.meta
        self.saveState()
        if m.get("watermark"):
            self.setFillColor(colors.Color(0.85, 0.2, 0.2, alpha=0.13))
            self.setFont("Fira-Bold", 38)
            self.translate(PAGE_W / 2, PAGE_H / 2)
            self.rotate(35)
            self.drawCentredString(0, 0, m["watermark"])
            self.rotate(-35)
            self.translate(-PAGE_W / 2, -PAGE_H / 2)
        self.setFillColor(OAK)
        self.rect(MARGIN, PAGE_H - 12 * mm, 14 * mm, 1.2, fill=1, stroke=0)
        self.setFont("Fira-SemiBold", 7.5)
        self.setFillColor(INK)
        self.drawString(MARGIN, PAGE_H - 10 * mm, "OAKCRAFT FURNITURE")
        self.setFont("Fira", 7.5)
        self.setFillColor(MUTED)
        self.drawRightString(PAGE_W - MARGIN, PAGE_H - 10 * mm, "SEO PERFORMANCE & INTELLIGENCE REPORT")
        self.setStrokeColor(LINE)
        self.setLineWidth(0.5)
        self.line(MARGIN, 13 * mm, PAGE_W - MARGIN, 13 * mm)
        self.drawString(MARGIN, 9 * mm, f"{m.get('kind_label', '')} · {m.get('period', '')}")
        self.drawCentredString(PAGE_W / 2, 9 * mm, f"Generated {m.get('generated', '')}")
        self.drawRightString(PAGE_W - MARGIN, 9 * mm, f"Page {self._pageNumber} of {total}")
        self.restoreState()


def _cover(c, doc):
    m = doc.meta
    c.saveState()
    c.setFillColor(INK)
    c.rect(0, 0, PAGE_W, PAGE_H, fill=1, stroke=0)
    c.setFillColor(INK2)
    c.rect(0, 0, PAGE_W, 92 * mm, fill=1, stroke=0)
    c.setFillColor(OAK)
    c.rect(MARGIN, PAGE_H - 52 * mm, 4, 30 * mm, fill=1, stroke=0)
    c.setFillColor(colors.white)
    c.setFont("Fira-Bold", 13)
    c.drawString(MARGIN + 10, PAGE_H - 30 * mm, "OAKCRAFT FURNITURE")
    c.setFont("Fira", 9)
    c.setFillColor(colors.HexColor("#C9CDD4"))
    c.drawString(MARGIN + 10, PAGE_H - 36 * mm, "oakcraft.in · Office chairs & furniture manufacturer · Delhi, India")
    c.setFillColor(colors.white)
    c.setFont("Fira-Bold", 30)
    c.drawString(MARGIN, PAGE_H - 92 * mm, "SEO PERFORMANCE &")
    c.drawString(MARGIN, PAGE_H - 104 * mm, "INTELLIGENCE REPORT")
    c.setFillColor(OAK)
    c.setFont("Fira-SemiBold", 13)
    c.drawString(MARGIN, PAGE_H - 118 * mm, m.get("kind_label", "").upper())
    c.setFillColor(colors.HexColor("#E5E7EB"))
    c.setFont("Fira", 10.5)
    c.drawString(MARGIN, PAGE_H - 128 * mm, f"Reporting period: {m.get('period', '')}")
    c.drawString(MARGIN, PAGE_H - 135 * mm, f"Compared with: {m.get('previous', '')}")
    c.drawString(MARGIN, PAGE_H - 142 * mm, f"Report generated: {m.get('generated', '')}")
    # score tiles
    tiles = m.get("tiles", [])[:4]
    if tiles:
        w = (FRAME_W - 3 * 6 * mm) / 4
        y = 52 * mm
        for i, t in enumerate(tiles):
            x = MARGIN + i * (w + 6 * mm)
            c.setFillColor(colors.HexColor("#2E3542"))
            c.roundRect(x, y, w, 26 * mm, 3 * mm, fill=1, stroke=0)
            c.setFillColor(colors.HexColor("#AEB4BF"))
            c.setFont("Fira", 7.5)
            c.drawString(x + 4 * mm, y + 20 * mm, t["label"].upper())
            c.setFillColor(colors.white)
            c.setFont("Fira-Bold", 17)
            c.drawString(x + 4 * mm, y + 10.5 * mm, t["value"])
            c.setFont("Fira", 7)
            c.setFillColor(colors.HexColor("#8B93A1"))
            c.drawString(x + 4 * mm, y + 4.5 * mm, t.get("note", "")[:38])
    c.setFillColor(colors.HexColor("#8B93A1"))
    c.setFont("Fira", 7.5)
    c.drawString(MARGIN, 30 * mm, "Data: Google Search Console, Google Analytics 4, PageSpeed Insights and the site crawl are")
    c.drawString(MARGIN, 26 * mm, "verified sources. DataForSEO figures (volumes, difficulty, competitors, backlinks) are third-party estimates.")
    c.drawString(MARGIN, 22 * mm, "AI text is labelled. No website change is made without approval. Confidential — for Oakcraft Furniture.")
    c.restoreState()


class ReportDoc(BaseDocTemplate):
    def __init__(self, filename, meta, **kw):
        super().__init__(filename, pagesize=A4, leftMargin=MARGIN, rightMargin=MARGIN, topMargin=18 * mm,
                         bottomMargin=18 * mm, title="Oakcraft SEO Performance & Intelligence Report",
                         author="Oakcraft SEO Intelligence AI", subject=meta.get("period", ""), **kw)
        self.meta = meta
        cover_frame = Frame(0, 0, PAGE_W, PAGE_H, id="cover", leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
        body = Frame(MARGIN, 18 * mm, FRAME_W, PAGE_H - 36 * mm, id="body", leftPadding=0, rightPadding=0,
                     topPadding=0, bottomPadding=0)
        self.addPageTemplates([PageTemplate(id="cover", frames=[cover_frame], onPage=_cover),
                               PageTemplate(id="body", frames=[body])])

    def afterFlowable(self, f):
        if isinstance(f, Paragraph) and f.style.name == "H1":
            text = f.getPlainText()
            key = f"sec-{self.seq.nextf('sec')}"
            self.canv.bookmarkPage(key)
            self.canv.addOutlineEntry(text, key, level=0)
            self.notify("TOCEntry", (0, text, self.page, key))


# --------------------------------------------------------------------------------------------- building blocks
class B:
    def __init__(self):
        self.s = styles()
        self.story: list = []

    def h1(self, n: int, title: str):
        self.story.append(CondPageBreak(60 * mm))
        self.story.append(Paragraph(f"{n}. {esc(title)}", self.s["H1"]))
        self.story.append(Table([[""]], colWidths=[18 * mm], rowHeights=[2],
                                style=[("BACKGROUND", (0, 0), (-1, -1), OAK)], hAlign="LEFT"))
        self.story.append(Spacer(1, 5))

    def h2(self, t: str):
        self.story.append(Paragraph(esc(t), self.s["H2"]))

    def source(self, t: str):
        if t:
            self.story.append(Paragraph(f"Source: {esc(t)}", self.s["source"]))

    def p(self, t: str, style: str = "body"):
        self.story.append(Paragraph(t, self.s[style]))

    def bullets(self, items: list[str]):
        for it in items:
            self.story.append(Paragraph(esc(it), self.s["bullet"], bulletText="•"))

    def na(self, reason: str):
        t = Table([[Paragraph(f"<b>Data not available.</b> {esc(reason)}", self.s["na"])]], colWidths=[FRAME_W])
        t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F5F5F4")),
                               ("BOX", (0, 0), (-1, -1), 0.5, LINE), ("LEFTPADDING", (0, 0), (-1, -1), 8),
                               ("TOPPADDING", (0, 0), (-1, -1), 7), ("BOTTOMPADDING", (0, 0), (-1, -1), 7)]))
        self.story += [t, Spacer(1, 6)]

    def table(self, headers: list[str], rows: list[list], widths: list[float], numeric: set[int] | None = None,
              sev_col: int | None = None, max_chars: int = 500, chunk: int = 150):
        numeric = numeric or set()
        total = sum(widths)
        cw = [FRAME_W * w / total for w in widths]
        head = [Paragraph(esc(h), self.s["thr" if i in numeric else "th"]) for i, h in enumerate(headers)]
        body = []
        for r in rows:
            cells = []
            for i, v in enumerate(r):
                txt = v if isinstance(v, str) else fmt(v)
                txt = txt[:max_chars] + ("…" if len(txt) > max_chars else "")
                style = "cellr" if i in numeric else "cell"
                if sev_col is not None and i == sev_col and str(v).lower() in SEV_COL:
                    cells.append(Paragraph(f'<font color="{SEV_COL[str(v).lower()].hexval()}"><b>{esc(str(v).title())}</b></font>',
                                           self.s["cell"]))
                else:
                    cells.append(Paragraph(esc(txt), self.s[style]))
            body.append(cells)
        if not body:
            self.na("No rows for this period.")
            return
        for i in range(0, len(body), chunk):
            part = body[i:i + chunk]
            t = Table([head] + part, colWidths=cw, repeatRows=1)
            st = [("BACKGROUND", (0, 0), (-1, 0), INK), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                  ("LINEBELOW", (0, 1), (-1, -1), 0.3, LINE), ("LEFTPADDING", (0, 0), (-1, -1), 4),
                  ("RIGHTPADDING", (0, 0), (-1, -1), 4), ("TOPPADDING", (0, 0), (-1, -1), 3.2),
                  ("BOTTOMPADDING", (0, 0), (-1, -1), 3.2)]
            for j in range(1, len(part) + 1):
                if j % 2 == 0:
                    st.append(("BACKGROUND", (0, j), (-1, j), ZEBRA))
            t.setStyle(TableStyle(st))
            self.story += [t, Spacer(1, 2)]
        self.story.append(Spacer(1, 6))

    def kpis(self, items: list[dict], per_row: int = 4):
        if not items:
            return
        w = FRAME_W / per_row
        cells = []
        for k in items:
            ch = k.get("change_pct")
            if ch is None:
                delta = '<font color="#9CA3AF">no comparison</font>'
            else:
                good = (ch < 0) if k.get("lower_is_better") else (ch > 0)
                col = "#15803D" if good else "#B91C1C" if ch else "#6B7280"
                arrow = "↑" if ch > 0 else "↓" if ch < 0 else "→"
                delta = f'<font color="{col}">{arrow} {abs(ch)}%</font> <font color="#9CA3AF">vs {esc(fmt(k.get("previous"), 1))}</font>'
            inner = Table([[Paragraph(esc(k["label"]).upper(), self.s["kpi_label"])],
                           [Paragraph(esc(fmt(k.get("current"), 1)), self.s["kpi_value"])],
                           [Paragraph(delta, self.s["kpi_delta"])],
                           [Paragraph(esc(k.get("source", "")), self.s["kpi_label"])]], colWidths=[w - 8])
            inner.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 7), ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                                       ("TOPPADDING", (0, 0), (-1, -1), 1.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5),
                                       ("BACKGROUND", (0, 0), (-1, -1), OAK_LIGHT),
                                       ("LINEBEFORE", (0, 0), (0, -1), 2, OAK)]))
            cells.append(inner)
        rows = [cells[i:i + per_row] for i in range(0, len(cells), per_row)]
        rows[-1] += [""] * (per_row - len(rows[-1]))
        t = Table(rows, colWidths=[w] * per_row)
        t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                               ("RIGHTPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
        self.story += [t, Spacer(1, 4)]

    def chart(self, fig, height_ratio: float = 0.38):
        buf = io.BytesIO()
        fig.savefig(buf, format="png", dpi=170, bbox_inches="tight", facecolor="white")
        plt.close(fig)
        buf.seek(0)
        img = Image(buf, width=FRAME_W, height=FRAME_W * height_ratio)
        self.story += [img, Spacer(1, 6)]


def _fig(w=7.2, h=2.7):
    fig, ax = plt.subplots(figsize=(w, h))
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(MPL["grid"])
    ax.tick_params(colors="#4B5563", labelsize=7.5)
    ax.grid(axis="y", color=MPL["grid"], linewidth=0.6)
    ax.set_axisbelow(True)
    plt.rcParams["font.family"] = "DejaVu Sans"
    return fig, ax


def line_chart(series: list[tuple[str, list[dict]]], ylabel: str = "", invert: bool = False):
    fig, ax = _fig()
    for i, (name, pts) in enumerate(series):
        if not pts:
            continue
        ax.plot(range(len(pts)), [p["value"] for p in pts], label=name, color=MPL["series"][i % 6],
                linewidth=1.8 if i == 0 else 1.2, linestyle="-" if i == 0 else "--")
        if i == 0:
            step = max(1, len(pts) // 8)
            ax.set_xticks(range(0, len(pts), step))
            ax.set_xticklabels([str(p["period"])[5:] if len(str(p["period"])) == 10 else str(p["period"])
                                for p in pts][::step], rotation=0)
    if invert:
        ax.invert_yaxis()
    ax.set_ylabel(ylabel, fontsize=8, color="#4B5563")
    if len(series) > 1:
        ax.legend(fontsize=7.5, frameon=False)
    return fig


def hbar(labels: list[str], values: list[float], color: str | None = None, xlabel: str = ""):
    fig, ax = _fig(7.2, max(1.6, 0.32 * len(labels) + 0.6))
    ax.grid(axis="x", color=MPL["grid"], linewidth=0.6)
    ax.grid(axis="y", visible=False)
    y = range(len(labels))[::-1]
    ax.barh(list(y), values, color=color or MPL["teal"], height=0.6)
    ax.set_yticks(list(y))
    ax.set_yticklabels([l[:60] for l in labels], fontsize=7.5)
    ax.set_xlabel(xlabel, fontsize=8, color="#4B5563")
    for yy, v in zip(y, values):
        ax.text(v, yy, f" {v:,.0f}", va="center", fontsize=7, color="#374151")
    return fig


def gauge(score: int | None, label: str):
    fig, ax = plt.subplots(figsize=(2.6, 2.6))
    s = score or 0
    col = "#15803D" if s >= 90 else "#0F9D8A" if s >= 75 else "#C0843A" if s >= 50 else "#C2410C" if s >= 25 else "#991B1B"
    ax.pie([s, 100 - s], colors=[col, "#E5E7EB"], startangle=90, counterclock=False,
           wedgeprops={"width": 0.22, "edgecolor": "white"})
    ax.text(0, 0.08, f"{score if score is not None else '—'}", ha="center", va="center", fontsize=26, fontweight="bold", color=MPL["ink"])
    ax.text(0, -0.28, label, ha="center", va="center", fontsize=9, color="#6B7280")
    ax.set_aspect("equal")
    return fig


# --------------------------------------------------------------------------------------------- sections
KIND_LABEL = {"daily": "Daily Report", "weekly": "Weekly Report", "monthly": "Monthly Report",
              "custom": "Custom Date Report", "audit": "Complete SEO Audit Report"}


def render(data: dict, path: str) -> int:
    _fonts()
    meta = data["meta"]
    period = f"{datetime.fromisoformat(meta['period_start']):%d %b %Y} – {datetime.fromisoformat(meta['period_end']):%d %b %Y}"
    gen = datetime.fromisoformat(meta["generated_at"].rstrip("Z")).strftime("%d %b %Y, %H:%M UTC")
    kpis = data.get("kpis", [])
    tiles = []
    for k in kpis[:4]:
        tiles.append({"label": k["label"], "value": fmt(k.get("current"), 1),
                      "note": (f"{'+' if (k.get('change_pct') or 0) > 0 else ''}{k['change_pct']}% vs previous"
                               if k.get("change_pct") is not None else k.get("source", ""))})
    doc_meta = {"kind_label": KIND_LABEL.get(meta["kind"], "Report"), "period": period, "generated": gen,
                "previous": meta.get("previous_period", ""), "tiles": tiles, "watermark": meta.get("watermark")}
    NumberedCanvas.meta = doc_meta
    doc = ReportDoc(path, doc_meta)
    b = B()
    s = b.s
    b.story += [NextPageTemplate("body"), PageBreak()]
    # table of contents
    b.story.append(Paragraph("Contents", s["H2"]))
    toc = TableOfContents()
    toc.levelStyles = [s["toc0"]]
    toc.dotsMinLevel = 0
    b.story += [toc, Spacer(1, 8)]
    conn = meta.get("connections", {})
    b.p("<b>Data sources for this report.</b> " + esc(", ".join(f"{k}: {v.replace('_', ' ')}" for k, v in conn.items())), "small")
    if meta.get("data_note"):
        b.p(esc(meta["data_note"]), "small")
    b.story.append(PageBreak())

    for n, (key, title) in enumerate(SECTIONS, start=2):
        sec = data.get(key) or {}
        b.h1(n, title)
        if key == "executive_summary":
            b.kpis(kpis)
        if sec.get("available") is False:
            b.na(sec.get("reason") or "No data.")
            continue
        b.source(sec.get("source", ""))
        RENDER.get(key, lambda b, s, d: None)(b, sec, data)

    if data.get("full_issue_list"):
        b.story.append(PageBreak())
        b.h1(len(SECTIONS) + 2, "Appendix — Full Issue List")
        b.source(f"Site audit #{meta.get('audit_id')} — every issue found, with the recommended fix")
        rows = [[r["id"], r["severity"], r["priority"], r["issue"], r["url"], r["fix"]] for r in data["full_issue_list"]]
        b.table(["ID", "Severity", "Prio", "Issue", "URL", "Recommended fix"], rows, [9, 8, 5, 17, 30, 31], sev_col=1)
    doc.multiBuild(b.story, canvasmaker=NumberedCanvas)
    from pypdf import PdfReader
    return len(PdfReader(path).pages)


def r_exec(b: B, sec, d):
    b.h2("Key points")
    b.bullets(sec.get("bullets") or [])
    if sec.get("note"):
        b.p(esc(sec["note"]), "small")


def r_health(b: B, sec, d):
    t = Table([[Image(_png(gauge(sec.get("overall"), sec.get("band", ""))), width=52 * mm, height=52 * mm),
                _health_side(b, sec)]], colWidths=[58 * mm, FRAME_W - 58 * mm])
    t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
    b.story += [t, Spacer(1, 6)]
    if sec.get("history") and len(sec["history"]) > 1:
        b.h2("Score history")
        b.chart(line_chart([("Overall", [{"period": h["label"], "value": h["overall"] or 0} for h in sec["history"]]),
                            ("Technical", [{"period": h["label"], "value": h["technical"] or 0} for h in sec["history"]])],
                           "score"), 0.3)
    if sec.get("drivers"):
        b.h2("What is driving the score")
        b.table(["Issue", "Severity", "URLs", "Score impact"],
                [[x["name"], x["severity"], x["pages"], f"-{x['penalty']}"] for x in sec["drivers"]], [50, 14, 10, 14],
                numeric={2, 3}, sev_col=1)
    if sec.get("formula"):
        b.p(esc(sec["formula"]), "small")


def _health_side(b: B, sec):
    sev = sec.get("by_severity", {})
    rows = [["Overall score", f"{sec.get('overall')}/100 ({sec.get('band')})"],
            ["On-page & technical health", f"{sec.get('health')}/100"], ["Technical SEO score", f"{sec.get('technical')}/100"],
            ["URLs crawled", fmt(sec.get("pages_crawled"))],
            ["Issues", f"Critical {sev.get('critical', 0)} · High {sev.get('high', 0)} · Medium {sev.get('medium', 0)} · Low {sev.get('low', 0)}"]]
    if sec.get("previous"):
        rows.append(["Previous audit", f"#{sec['previous']['id']}: {sec['previous']['overall']}/100"])
    t = Table([[Paragraph(esc(a), b.s["cellb"]), Paragraph(esc(v), b.s["cell"])] for a, v in rows],
              colWidths=[45 * mm, FRAME_W - 58 * mm - 45 * mm])
    t.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, -1), 0.3, LINE), ("TOPPADDING", (0, 0), (-1, -1), 4),
                           ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
    return t


def r_traffic(b: B, sec, d):
    series = [("Clicks (this period)", sec.get("clicks_daily", [])), ("Clicks (previous period)", sec.get("clicks_daily_prev", []))]
    if any(x[1] for x in series):
        b.h2("Daily organic clicks — Search Console")
        b.chart(line_chart(series, "clicks"), 0.36)
    if sec.get("sessions_daily"):
        b.h2("Daily organic sessions — Google Analytics 4")
        b.chart(line_chart([("Organic sessions", sec["sessions_daily"])], "sessions"), 0.3)
    if sec.get("monthly"):
        b.h2("Monthly organic clicks — last 12 months")
        m = sec["monthly"]
        fig, ax = _fig(7.2, 2.4)
        ax.bar(range(len(m)), [x["value"] for x in m], color=MPL["oak"])
        ax.set_xticks(range(len(m)))
        ax.set_xticklabels([x["period"][2:] for x in m], fontsize=7)
        b.chart(fig, 0.3)
    if sec.get("channels"):
        b.h2("All traffic by channel (GA4)")
        b.table(["Channel", "Sessions"], [[c["channel"], c["sessions"]] for c in sec["channels"]], [70, 30], numeric={1})


def r_search(b: B, sec, d):
    cmp = sec.get("comparison")
    if cmp:
        cur, prev, ch = cmp["current"], cmp["previous"], cmp["change_pct"]
        b.table(["Metric", "This period", "Previous period", "Change"],
                [["Clicks", cur["clicks"], prev["clicks"], f"{ch['clicks']}%" if ch["clicks"] is not None else "—"],
                 ["Impressions", cur["impressions"], prev["impressions"], f"{ch['impressions']}%" if ch["impressions"] is not None else "—"],
                 ["CTR", f"{cur['ctr']*100:.2f}%", f"{prev['ctr']*100:.2f}%", f"{ch['ctr']}%" if ch["ctr"] is not None else "—"],
                 ["Average position", f"{cur['position']:.1f}", f"{prev['position']:.1f}", f"{ch['position']}%" if ch["position"] is not None else "—"]],
                [34, 22, 22, 22], numeric={1, 2, 3})
    if sec.get("findings"):
        b.h2("What explains the change")
        b.bullets([("[Verified] " if f["basis"] == "verified" else "[Inference] ") + f["text"] for f in sec["findings"]])
    rc = sec.get("ranking_counts")
    if rc:
        b.p(f"Queries with impressions: <b>{rc['total']:,}</b> · average position in top 3: <b>{rc['top3']:,}</b> · top 10: "
            f"<b>{rc['top10']:,}</b> · top 20: <b>{rc['top20']:,}</b>.")
    if sec.get("top_queries"):
        b.h2("Top search queries")
        b.table(["Query", "Clicks", "Impressions", "CTR", "Position"],
                [[q["query"], q["clicks"], q["impressions"], f"{q['ctr']*100:.1f}%", f"{q['position']:.1f}"] for q in sec["top_queries"]],
                [46, 12, 16, 12, 14], numeric={1, 2, 3, 4})
    if sec.get("devices"):
        b.h2("Devices and countries")
        b.chart(hbar([x["device"].title() for x in sec["devices"]], [x["clicks"] for x in sec["devices"]], MPL["teal"], "clicks"), 0.2)
    if sec.get("countries"):
        b.chart(hbar([x["country"].upper() for x in sec["countries"]], [x["clicks"] for x in sec["countries"]], MPL["oak"], "clicks"), 0.3)


def r_rankings(b: B, sec, d):
    b.p(f"Tracked keywords: <b>{sec.get('tracked')}</b>")
    for src, s in sec.get("sources", {}).items():
        b.h2(s["source_label"] + f" — {s['location']}, {s['device']}")
        bk = s["buckets"]
        b.table(["Top 3", "Top 10", "Top 20", "Top 100", "Not ranking", "Improved", "Declined", "New", "Lost"],
                [[bk["top3"], bk["top10"], bk["top20"], bk["top100"], bk["not_ranking"], len(s["improved"]),
                  len(s["declined"]), len(s["new"]), len(s["lost"])]], [1] * 9, numeric=set(range(9)))
        rows = [[r["keyword"], r["position"] if r["position"] is not None else "—", _delta(r["change_1d"]),
                 _delta(r["change_7d"]), _delta(r["change_30d"])] for r in s["rows"]]
        b.table(["Keyword", "Position", "1 day", "7 days", "30 days"], rows, [52, 12, 12, 12, 12], numeric={1, 2, 3, 4})


def _delta(v):
    if v is None:
        return "—"
    return f"+{v}" if v > 0 else str(v)


def r_opps(b: B, sec, d):
    b.table(["Keyword", "Volume*", "KD*", "Intent", "GSC pos", "Score", "Recommended action"],
            [[r["keyword"], r["volume"], r["difficulty"], r["intent"] or "—", r["position"],
              f"{r['score']}{' (partial)' if r['partial'] else ''}", r["action"]] for r in sec["rows"]],
            [20, 8, 6, 13, 8, 9, 36], numeric={1, 2, 4})
    b.p("* Search volume and keyword difficulty are DataForSEO estimates. 'Partial' scores lack one or more inputs.", "small")


def r_tech(b: B, sec, d):
    if sec.get("by_category"):
        items = sorted(sec["by_category"].items(), key=lambda x: -x[1])
        b.chart(hbar([k for k, _ in items], [v for _, v in items], MPL["oak"], "issues"), 0.32)
    b.h2(f"Issue types ({sec.get('total', 0)} issues)")
    b.table(["Issue", "Category", "Severity", "Prio", "URLs", "Recommended fix"],
            [[r["issue"], r["category"], r["severity"], r["priority"], r["pages"], r["fix"]] for r in sec["issue_types"]],
            [22, 15, 9, 6, 7, 41], numeric={4}, sev_col=2)
    t = sec.get("technical") or {}
    if t.get("crawl_budget_recommendations"):
        b.h2("Crawl budget & architecture")
        b.bullets(t["crawl_budget_recommendations"])
    ui = sec.get("url_inspection") or {}
    if ui.get("inspected"):
        b.p(f"Google URL Inspection: <b>{ui['indexed']}</b> of <b>{ui['inspected']}</b> inspected URLs are indexed [Verified: Search Console].")


def r_speed(b: B, sec, d):
    rows = []
    for r in sec["rows"]:
        f = ((r.get("field") or {}).get("page") or {})
        lab = r.get("lab") or {}
        rows.append([r["url"], r["strategy"], r.get("performance"), r.get("seo"),
                     f"{(f.get('lcp_ms') or {}).get('p75') or '—'} / {lab.get('lcp_ms', '—')}",
                     f"{(f.get('inp_ms') or {}).get('p75') or '—'}",
                     f"{(f.get('cls') or {}).get('p75') if (f.get('cls') or {}).get('p75') is not None else '—'} / {lab.get('cls', '—')}"])
    b.table(["URL", "Device", "Perf", "SEO", "LCP ms field/lab", "INP ms", "CLS field/lab"], rows, [34, 9, 7, 7, 16, 10, 17],
            numeric={2, 3})
    b.p("Field data = real Chrome users (CrUX, 28-day p75). Lab = Lighthouse test run. Good thresholds: LCP ≤ 2,500 ms, "
        "INP ≤ 200 ms, CLS ≤ 0.1.", "small")


def r_backlinks(b: B, sec, d):
    s = sec.get("summary") or {}
    b.table(["Backlinks", "Referring domains", "Domain rank", "Spam score", "Broken backlinks", "Flagged links"],
            [[s.get("backlinks"), s.get("referring_domains"), s.get("rank"), s.get("backlinks_spam_score"),
              s.get("broken_backlinks"), sec.get("flagged")]], [1] * 6, numeric=set(range(6)))
    if s.get("anchor_mix"):
        mix = sorted(s["anchor_mix"].items(), key=lambda x: -x[1])
        b.h2("Anchor text mix")
        b.chart(hbar([k for k, _ in mix], [v for _, v in mix], MPL["teal"], "backlinks"), 0.22)
    if sec.get("referring_domains"):
        b.h2("Top referring domains")
        b.table(["Domain", "Rank", "Backlinks", "Spam score"],
                [[r.get("domain"), r.get("rank"), r.get("backlinks"), r.get("spam_score")] for r in sec["referring_domains"][:20]],
                [50, 15, 15, 20], numeric={1, 2, 3})


def r_comp(b: B, sec, d):
    cols = sec.get("columns") or []
    rows = []
    for c in cols:
        o = c.get("overview") or {}
        bl = c.get("backlinks") or {}
        rows.append([c["domain"] + (" (Oakcraft)" if c["is_own"] else ""), o.get("organic_keywords"), o.get("estimated_traffic"),
                     o.get("top3"), o.get("top10"), bl.get("backlinks"), bl.get("referring_domains")])
    b.table(["Domain", "Organic keywords", "Est. traffic", "Top 3", "Top 10", "Backlinks", "Ref. domains"], rows,
            [26, 13, 13, 10, 10, 14, 14], numeric={1, 2, 3, 4, 5, 6})
    if sec.get("counts"):
        c = sec["counts"]
        b.p(f"Keyword overlap — shared: <b>{c['shared']}</b>, missing: <b>{c['missing']}</b>, untapped: <b>{c['untapped']}</b>, "
            f"weak: <b>{c['weak']}</b>, strong: <b>{c['strong']}</b>, unique to Oakcraft: <b>{c['unique']}</b>.")
    if sec.get("top_opportunities"):
        b.h2("Top keyword opportunities (competitors rank, Oakcraft does not)")
        doms = [c["domain"] for c in cols]
        b.table(["Keyword", "Volume*"] + doms, [[r["keyword"], r["volume"]] + [r["positions"].get(dm) for dm in doms]
                                               for r in sec["top_opportunities"]],
                [30, 10] + [60 / max(len(doms), 1)] * len(doms), numeric=set(range(1, 2 + len(doms))))
    b.p("All competitor figures are DataForSEO estimates, not Google Analytics or Search Console data.", "small")


def r_pages(b: B, sec, d):
    b.table(["Page", "Clicks", "Impressions", "CTR", "Position"],
            [[r["page"], r["clicks"], r["impressions"], f"{r['ctr']*100:.1f}%", f"{r['position']:.1f}"] for r in sec["rows"]],
            [52, 11, 14, 10, 13], numeric={1, 2, 3, 4})


def r_under(b: B, sec, d):
    b.table(["Page", "Clicks", "Impr.", "Position", "Why it is underperforming"],
            [[r["page"], r["clicks"], r["impressions"], f"{r['position']:.1f}", "; ".join(r["reasons"])] for r in sec["rows"]],
            [38, 8, 9, 9, 36], numeric={1, 2, 3})


def r_content(b: B, sec, d):
    b.table(["Thin pages", "Near-duplicate pages", "Pages missing title/meta", "Drafts created"],
            [[sec.get("thin_pages"), sec.get("duplicate_pages"), sec.get("pages_missing_title_or_meta"),
              len(sec.get("drafts_created") or [])]], [1, 1, 1, 1], numeric={0, 1, 2, 3})
    if sec.get("drafts_created"):
        b.table(["Topic", "Type", "Keyword", "Status"], [[x["topic"], x["type"], x["keyword"], x["status"]]
                                                       for x in sec["drafts_created"]], [38, 16, 24, 22])


def r_local(b: B, sec, d):
    b.table(["City", "Dedicated pages", "Maps position", "Local keywords", "Next step"],
            [[c["city"], c["dedicated_pages"], c["maps_position"] if c["maps_position"] else ("not in top results" if c["maps_checked"] else "not checked"),
              c["keywords"], c["recommendation"]] for c in sec["cities"]], [13, 10, 13, 10, 54], numeric={1, 3})
    rv = sec.get("reviews") or {}
    if rv:
        b.p(f"Google reviews: <b>{rv.get('count')}</b>, average <b>{rv.get('average')}</b>, unanswered <b>{rv.get('unanswered')}</b> "
            f"[Verified: Business Profile].")
    elif not sec.get("gbp_connected"):
        b.p("Google Business Profile is not connected, so reviews and profile data are not included.", "small")


def r_critical(b: B, sec, d):
    b.table(["Severity", "Issue", "URL", "Fix"], [[r["severity"], r["issue"], r["url"], r["fix"]] for r in sec["rows"]],
            [9, 20, 36, 35], sev_col=0)


def r_pending(b: B, sec, d):
    b.p(f"<b>{sec.get('total', 0)}</b> change(s) are waiting for approval or implementation. Nothing below has been applied "
        f"to the live website.")
    b.table(["ID", "Type", "URL", "State", "Risk", "Proposed value"],
            [[r["id"], r["type"], r["url"], r["state"], r["risk"], r["proposed"]] for r in sec["rows"]], [12, 14, 28, 10, 8, 28])


def r_impl(b: B, sec, d):
    if not sec.get("rows"):
        b.p("No changes were implemented during this period.")
        return
    b.table(["ID", "Type", "URL", "State", "Approved by", "Verified", "Live check"],
            [[r["id"], r["type"], r["url"], r["state"], r["approved_by"], r["verified"], r["observed"]] for r in sec["rows"]],
            [12, 15, 25, 9, 14, 10, 15])
    b.p("'Verified' means the approved value was found on the live page by an automated check.", "small")


def r_plan(b: B, sec, d):
    for wk in range(1, 5):
        rows = [r for r in sec["rows"] if r["week"] == wk]
        if rows:
            b.h2(f"Week {wk}")
            b.table(["Task", "Prio", "Problem", "Action", "Basis"], [[r["task"], r["priority"], r["problem"], r["action"], r["basis"]]
                                                                   for r in rows], [10, 6, 32, 42, 10])


def r_ai(b: B, sec, d):
    b.bullets(sec.get("items") or [])
    if sec.get("kind") == "ai":
        b.p("AI recommendations are suggestions; every website change still goes through the Approval Centre.", "small")


def _png(fig):
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=170, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    buf.seek(0)
    return buf


RENDER = {"executive_summary": r_exec, "seo_health": r_health, "organic_traffic": r_traffic,
          "search_performance": r_search, "keyword_rankings": r_rankings, "keyword_opportunities": r_opps,
          "technical_audit": r_tech, "website_speed": r_speed, "backlinks": r_backlinks, "competitors": r_comp,
          "top_pages": r_pages, "underperforming_pages": r_under, "content_analysis": r_content, "local_seo": r_local,
          "critical_issues": r_critical, "pending_approvals": r_pending, "implemented_changes": r_impl,
          "action_plan": r_plan, "ai_recommendations": r_ai}
