import { useEffect, useRef } from "react";
import {
  ArcElement, BarController, BarElement, CategoryScale, Chart, DoughnutController, Filler, Legend, LinearScale,
  LineController, LineElement, PointElement, Tooltip,
} from "chart.js";

Chart.register(LineController, LineElement, PointElement, BarController, BarElement, DoughnutController, ArcElement,
  CategoryScale, LinearScale, Filler, Tooltip, Legend);

const css = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
export const palette = () => [css("--accent"), css("--accent-2"), css("--brand"), css("--blue"), css("--green"), css("--orange"), css("--red")];

function hexA(color, a) {
  if (!color.startsWith("#")) return color;
  const n = parseInt(color.slice(1), 16);
  return `rgba(${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255}, ${a})`;
}

// Generic Chart.js wrapper; rebuilt when data/theme change.
export function ChartBox({ type = "line", labels, datasets, height = 260, options = {}, theme, fill = true, stacked = false, horizontal = false, legend }) {
  const ref = useRef(null);
  const chart = useRef(null);
  useEffect(() => {
    if (!ref.current) return;
    const cols = palette();
    const grid = css("--grid-line");
    const muted = css("--muted");
    const ds = datasets.map((d, i) => {
      const c = d.color || cols[i % cols.length];
      if (type === "doughnut") return { borderWidth: 0, backgroundColor: d.colors || cols, ...d };
      if (type === "bar") return { backgroundColor: hexA(c, 0.85), borderRadius: 6, maxBarThickness: 38, ...d };
      return {
        borderColor: c, borderWidth: 2, pointRadius: (labels || []).length < 4 ? 4 : 0, pointBackgroundColor: c, pointHoverRadius: 4, tension: 0.35, fill: fill && i === 0 ? "origin" : false,
        backgroundColor: (ctx) => {
          const { chart: ch } = ctx;
          if (!ch.chartArea) return hexA(c, 0.15);
          const g = ch.ctx.createLinearGradient(0, ch.chartArea.top, 0, ch.chartArea.bottom);
          g.addColorStop(0, hexA(c, 0.35));
          g.addColorStop(1, hexA(c, 0.0));
          return g;
        },
        ...d,
      };
    });
    chart.current?.destroy();
    chart.current = new Chart(ref.current, {
      type,
      data: { labels, datasets: ds },
      options: {
        responsive: true, maintainAspectRatio: false, animation: { duration: 350 }, indexAxis: horizontal ? "y" : "x",
        interaction: { mode: "index", intersect: false },
        plugins: {
          legend: { display: legend ?? (datasets.length > 1 || type === "doughnut"), labels: { color: muted, boxWidth: 10, boxHeight: 10, usePointStyle: true, font: { family: "Inter", size: 12 } } },
          tooltip: { backgroundColor: css("--card-2"), titleColor: css("--text"), bodyColor: css("--text-2"), borderColor: css("--border-2"), borderWidth: 1, padding: 10 },
        },
        scales: type === "doughnut" ? {} : {
          x: { stacked, grid: { display: horizontal, color: grid }, ticks: { color: muted, maxRotation: 0, autoSkip: true, maxTicksLimit: 10, font: { family: "Inter", size: 11 } }, border: { display: false } },
          y: { stacked, grid: { color: grid, display: !horizontal }, ticks: { color: muted, font: { family: "Inter", size: 11 } }, border: { display: false }, ...(options.y || {}) },
          ...(options.y2 ? { y2: { position: "right", grid: { display: false }, ticks: { color: muted }, border: { display: false }, ...options.y2 } } : {}),
        },
        cutout: type === "doughnut" ? "72%" : undefined,
        ...options.extra,
      },
    });
    return () => chart.current?.destroy();
  }, [JSON.stringify(labels), JSON.stringify(datasets.map((d) => ({ ...d, data: d.data }))), type, theme, height, stacked, horizontal]);
  return <div style={{ position: "relative", height }}><canvas ref={ref} /></div>;
}

export function Sparkline({ values, color = "var(--accent)" }) {
  if (!values || values.length < 2) return null;
  const w = 160, h = 48;
  const min = Math.min(...values), max = Math.max(...values);
  const sx = (i) => (i / (values.length - 1)) * w;
  const sy = (v) => h - 4 - ((v - min) / (max - min || 1)) * (h - 10);
  const d = values.map((v, i) => `${i ? "L" : "M"}${sx(i).toFixed(1)},${sy(v).toFixed(1)}`).join(" ");
  const id = `sg${Math.random().toString(36).slice(2, 8)}`;
  return (
    <svg className="spark" viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none" aria-hidden="true">
      <defs><linearGradient id={id} x1="0" x2="0" y1="0" y2="1"><stop offset="0" stopColor={color} stopOpacity="0.35" /><stop offset="1" stopColor={color} stopOpacity="0" /></linearGradient></defs>
      <path d={`${d} L${w},${h} L0,${h} Z`} fill={`url(#${id})`} />
      <path d={d} fill="none" stroke={color} strokeWidth="2" vectorEffect="non-scaling-stroke" />
    </svg>
  );
}

export const BANDS = [
  { label: "Excellent", min: 90, max: 100, color: "var(--green)" },
  { label: "Good", min: 75, max: 89, color: "var(--accent)" },
  { label: "Fair", min: 50, max: 74, color: "var(--amber)" },
  { label: "Poor", min: 25, max: 49, color: "var(--orange)" },
  { label: "Critical", min: 0, max: 24, color: "var(--red)" },
];
export const bandOf = (s) => (s === null || s === undefined ? null : BANDS.find((b) => s >= b.min && s <= b.max));

// Arc gauge (270°) like the reference design.
export function Gauge({ value, size = 170, label = "/100", thickness = 14 }) {
  const b = bandOf(value);
  const r = (size - thickness) / 2;
  const c = size / 2;
  const start = 135, sweep = 270;
  const pt = (ang) => [c + r * Math.cos((ang * Math.PI) / 180), c + r * Math.sin((ang * Math.PI) / 180)];
  const arc = (from, to) => {
    const [x1, y1] = pt(from), [x2, y2] = pt(to);
    return `M${x1},${y1} A${r},${r} 0 ${to - from > 180 ? 1 : 0} 1 ${x2},${y2}`;
  };
  const v = Math.max(0, Math.min(100, value ?? 0));
  return (
    <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} role="img" aria-label={`Score ${value ?? "unknown"}`}>
      <path d={arc(start, start + sweep)} stroke="var(--card-3)" strokeWidth={thickness} fill="none" strokeLinecap="round" />
      {value !== null && value !== undefined && v > 0 && (
        <path d={arc(start, start + (sweep * v) / 100)} stroke={b?.color || "var(--accent)"} strokeWidth={thickness} fill="none" strokeLinecap="round" />
      )}
      <text x={c} y={c + 4} textAnchor="middle" fontFamily="JetBrains Mono" fontWeight="700" fontSize={size * 0.26} fill={b?.color || "var(--faint)"}>{value ?? "—"}</text>
      <text x={c} y={c + size * 0.18} textAnchor="middle" fontFamily="Inter" fontSize={size * 0.085} fill="var(--muted)">{label}</text>
    </svg>
  );
}
