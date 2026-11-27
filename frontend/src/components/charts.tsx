import { useState } from "react";
import {
  Area, Bar, BarChart, CartesianGrid, ComposedChart, Line, ReferenceLine, ResponsiveContainer, Scatter,
  Tooltip, XAxis, YAxis,
} from "recharts";
import { fmt } from "../api";

const AX = { stroke: "var(--c-axis)", tickLine: false, axisLine: { stroke: "var(--c-axis)" } } as const;

function Tip({ active, payload, label, render }: any) {
  if (!active || !payload?.length) return null;
  return (
    <div className="rounded-lg border border-line bg-surface px-3 py-2 text-xs shadow-lg">
      <div className="mb-1 font-semibold">{fmt.dayLong(label)}</div>
      {render(payload[0].payload)}
    </div>
  );
}

const Row = ({ k, v, sw }: { k: string; v: any; sw?: string }) => (
  <div className="flex items-center justify-between gap-4">
    <span className="flex items-center gap-1.5 text-muted">
      {sw && <span className="inline-block h-2 w-2 rounded-full" style={{ background: sw }} />}
      {k}
    </span>
    <span className="tnum font-medium">{v}</span>
  </div>
);

/** Observed vs expected with a ±2σ band, anomalies as markers, holidays shaded. */
export function ActivityChart({ data, y = "observed", yLabel = "Transactions", height = 260, valueFmt = fmt.int,
  holidays = {}, onPick, trainEnd }: {
  data: any[]; y?: string; yLabel?: string; height?: number; valueFmt?: (v: number) => string;
  holidays?: Record<string, string>; onPick?: (d: any) => void; trainEnd?: string;
}) {
  const rows = data.map((d) => ({ ...d, band: d.lower !== undefined && d.upper !== undefined ? [d.lower, d.upper] : undefined,
    anomalyMark: d.flag || d.anomalies ? d[y] : null }));
  const hasExpected = rows.some((r) => r.expected !== null && r.expected !== undefined);
  return (
    <ResponsiveContainer width="100%" height={height}>
      <ComposedChart data={rows} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}
        onClick={(e: any) => e?.activePayload && onPick?.(e.activePayload[0].payload)}>
        <CartesianGrid vertical={false} strokeDasharray="0" />
        <XAxis dataKey="date" tickFormatter={fmt.day} {...AX} minTickGap={24} />
        <YAxis {...AX} width={56} tickFormatter={(v) => (Math.abs(v) >= 1e6 ? `${(v / 1e6).toFixed(1)}M` : Math.abs(v) >= 1e3 ? `${(v / 1e3).toFixed(0)}k` : v)} />
        {Object.keys(holidays).filter((h) => rows.some((r) => r.date === h)).map((h) => (
          <ReferenceLine key={h} x={h} stroke="var(--c-warning)" strokeWidth={6} strokeOpacity={0.35}
            label={{ value: `holiday: ${holidays[h]}`, position: "insideTopLeft", fontSize: 10, fill: "var(--c-text2)" }} />
        ))}
        {trainEnd && <ReferenceLine x={trainEnd} stroke="var(--c-axis)" strokeDasharray="3 3"
          label={{ value: "test →", position: "insideTopRight", fontSize: 10, fill: "var(--c-text2)" }} />}
        {rows.some((r) => r.band) && <Area dataKey="band" stroke="none" fill="var(--c-band)" isAnimationActive={false} />}
        {hasExpected && <Line dataKey="expected" stroke="var(--c-expected)" strokeDasharray="4 3" strokeWidth={1.5} dot={false} isAnimationActive={false} />}
        <Line dataKey={y} stroke="var(--c-series)" strokeWidth={2} dot={false} isAnimationActive={false} activeDot={{ r: 4 }} />
        <Scatter dataKey="anomalyMark" fill="var(--c-critical)" stroke="var(--c-surface)" strokeWidth={2} shape="circle" isAnimationActive={false} />
        <Tooltip content={<Tip render={(p: any) => (
          <div className="min-w-44 space-y-0.5">
            <Row k={yLabel} v={valueFmt(p[y])} sw="var(--c-series)" />
            {p.expected !== null && p.expected !== undefined && <Row k="Expected" v={valueFmt(p.expected)} sw="var(--c-expected)" />}
            {p.rejection_rate !== undefined && p.rejection_rate !== null && <Row k="Rejection rate" v={fmt.pct(p.rejection_rate)} />}
            {(p.anomalies > 0 || p.flag) ? <Row k="Anomalies" v={p.anomalies ?? (p.signal || "flagged")} sw="var(--c-critical)" /> : null}
            {p.score !== undefined && p.score !== null && <Row k="Anomaly score" v={Math.round(p.score)} />}
            {p.holiday && <div className="pt-1 text-muted">Holiday: {p.holiday}</div>}
          </div>
        )} />} cursor={{ stroke: "var(--c-axis)" }} />
      </ComposedChart>
    </ResponsiveContainer>
  );
}

export function Sparkline({ values, expected, width = 110, height = 28 }: { values: number[]; expected?: (number | null)[]; width?: number; height?: number }) {
  const all = [...values, ...(expected || []).filter((x): x is number => x !== null)];
  const max = Math.max(1, ...all);
  const pts = (arr: (number | null)[]) => arr.map((v, i) => `${(i / Math.max(1, arr.length - 1)) * width},${height - 2 - ((v ?? 0) / max) * (height - 4)}`).join(" ");
  return (
    <svg width={width} height={height} aria-hidden>
      {expected && <polyline points={pts(expected)} fill="none" stroke="var(--c-expected)" strokeWidth={1} strokeDasharray="3 2" />}
      <polyline points={pts(values)} fill="none" stroke="var(--c-series)" strokeWidth={1.6} strokeLinejoin="round" />
    </svg>
  );
}

/** Sequential single-hue heat (anomaly score) with flagged cells ringed. */
const HEAT = ["#f1f3f6", "#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#2370cd", "#1757ac", "#0e3d7e"];
export function heatColor(score: number) {
  const i = Math.min(HEAT.length - 1, Math.floor((score / 100) * HEAT.length));
  return HEAT[i];
}

export function Heatmap({ rows, onCell, holidays = {} }: { rows: any[]; onCell?: (m: string, d: string) => void; holidays?: Record<string, string> }) {
  const [hover, setHover] = useState<any>(null);
  if (!rows.length) return null;
  const allDates = Array.from(new Set(rows.flatMap((r) => r.cells.map((c: any) => c.date)))).sort() as string[];
  return (
    <div className="relative">
      <div className="overflow-x-auto">
        <table className="w-full border-separate" style={{ borderSpacing: 2 }}>
          <thead>
            <tr>
              <th className="w-16" />
              {allDates.map((d, i) => (
                <th key={d} className="text-[10px] font-normal text-muted tnum" style={{ minWidth: 12 }}>
                  {(i % (allDates.length > 40 ? 5 : 2) === 0 || holidays[d]) ? <span className={holidays[d] ? "text-warn font-semibold" : ""}>{d.slice(8)}</span> : ""}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => {
              const byDate = Object.fromEntries(r.cells.map((c: any) => [c.date, c]));
              return (
                <tr key={r.merchant_id}>
                  <td className="pr-2 text-xs text-muted whitespace-nowrap tnum">{r.merchant_id}</td>
                  {allDates.map((d) => {
                    const c = byDate[d];
                    if (!c) return <td key={d} className="h-[18px] rounded-[3px] bg-transparent" />;
                    return (
                      <td key={d} onClick={() => onCell?.(r.merchant_id, d)}
                        onMouseEnter={(e) => setHover({ ...c, m: r.merchant_id, x: (e.target as HTMLElement).offsetLeft, y: (e.target as HTMLElement).offsetTop })}
                        onMouseLeave={() => setHover(null)}
                        className="h-[18px] cursor-pointer rounded-[3px] hover:opacity-80"
                        style={{ background: heatColor(c.score ?? 0), boxShadow: c.flag ? "inset 0 0 0 2px var(--c-critical)" : undefined }} />
                    );
                  })}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {hover && (
        <div className="pointer-events-none absolute z-10 rounded-lg border border-line bg-surface px-3 py-2 text-xs shadow-lg"
          style={{ left: Math.max(0, hover.x - 120), top: hover.y + 24 }}>
          <div className="font-semibold">{hover.m} · {fmt.dayLong(hover.date)}</div>
          <div className="text-muted">Score <b className="text-ink">{Math.round(hover.score)}</b> · {hover.n} tx (expected {hover.exp})</div>
          {hover.flag ? <div className="text-crit">Flagged: {hover.signal?.replace(/_/g, " ").toLowerCase()}</div> : null}
        </div>
      )}
      <div className="mt-2 flex flex-wrap items-center gap-3 text-[11px] text-muted">
        <span>Anomaly score</span>
        <span className="flex items-center gap-0.5">{HEAT.map((c) => <span key={c} className="h-2.5 w-4 rounded-sm" style={{ background: c }} />)}</span>
        <span>0 → 100</span>
        <span className="ml-3 inline-flex items-center gap-1"><span className="h-3 w-3 rounded-[3px]" style={{ boxShadow: "inset 0 0 0 2px var(--c-critical)" }} /> flagged anomaly</span>
        <span className="inline-flex items-center gap-1"><span className="font-semibold text-warn">01</span> public holiday</span>
      </div>
    </div>
  );
}

export function HourlyChart({ byStatus, typical, height = 200 }: { byStatus: Record<string, number[]>; typical?: number[]; height?: number }) {
  const hours = Array.from({ length: 24 }, (_, h) => h);
  const data = hours.map((h) => ({
    hour: h, Accepted: byStatus.Accepted?.[h] || 0, Declined: byStatus.Declined?.[h] || 0,
    Other: (byStatus.Cancelled?.[h] || 0) + (byStatus.Refunded?.[h] || 0), typical: typical?.[h],
  }));
  return (
    <ResponsiveContainer width="100%" height={height}>
      <ComposedChart data={data} margin={{ top: 6, right: 6, left: 0, bottom: 0 }}>
        <CartesianGrid vertical={false} />
        <XAxis dataKey="hour" {...AX} tickFormatter={(h) => `${h}h`} interval={2} />
        <YAxis {...AX} width={28} allowDecimals={false} />
        <Bar dataKey="Accepted" stackId="a" fill="var(--c-series)" stroke="var(--c-surface)" strokeWidth={1} isAnimationActive={false} />
        <Bar dataKey="Declined" stackId="a" fill="var(--c-critical)" stroke="var(--c-surface)" strokeWidth={1} isAnimationActive={false} />
        <Bar dataKey="Other" stackId="a" fill="var(--c-series-2)" stroke="var(--c-surface)" strokeWidth={1} radius={[3, 3, 0, 0]} isAnimationActive={false} />
        {typical && <Line dataKey="typical" stroke="var(--c-expected)" strokeDasharray="4 3" dot={false} strokeWidth={1.5} isAnimationActive={false} />}
        <Tooltip cursor={{ fill: "var(--c-band)" }} content={({ active, payload, label }: any) => active && payload?.length ? (
          <div className="rounded-lg border border-line bg-surface px-3 py-2 text-xs shadow-lg min-w-36">
            <div className="font-semibold mb-1">{String(label).padStart(2, "0")}:00–{String(label).padStart(2, "0")}:59</div>
            <Row k="Accepted" v={payload[0].payload.Accepted} sw="var(--c-series)" />
            <Row k="Rejected" v={payload[0].payload.Declined} sw="var(--c-critical)" />
            <Row k="Cancelled/refunded" v={payload[0].payload.Other} sw="var(--c-series-2)" />
            {typical && <Row k="Typical day" v={payload[0].payload.typical} sw="var(--c-expected)" />}
          </div>) : null} />
      </ComposedChart>
    </ResponsiveContainer>
  );
}

export function Legend({ items }: { items: { label: string; color: string; dashed?: boolean; dot?: boolean }[] }) {
  return (
    <div className="flex flex-wrap items-center gap-4 text-xs text-muted">
      {items.map((i) => (
        <span key={i.label} className="inline-flex items-center gap-1.5">
          {i.dot ? <span className="h-2.5 w-2.5 rounded-full" style={{ background: i.color }} /> :
            <span className="w-5" style={{ borderTop: `2px ${i.dashed ? "dashed" : "solid"} ${i.color}` }} />}
          {i.label}
        </span>
      ))}
    </div>
  );
}

export function HBar({ items, max, fmtV = (v: number) => v.toString() }: { items: { label: string; value: number; sub?: string }[]; max?: number; fmtV?: (v: number) => string }) {
  const m = max ?? Math.max(1e-9, ...items.map((i) => i.value));
  return (
    <div className="space-y-2">
      {items.map((i) => (
        <div key={i.label}>
          <div className="flex justify-between text-xs"><span className="truncate">{i.label}</span><span className="tnum font-medium">{fmtV(i.value)}</span></div>
          <div className="mt-1 h-1.5 rounded-full bg-raised">
            <div className="h-full rounded-full bg-accent" style={{ width: `${(i.value / m) * 100}%` }} />
          </div>
          {i.sub && <div className="mt-0.5 text-[11px] text-muted">{i.sub}</div>}
        </div>
      ))}
    </div>
  );
}

export function SimpleBars({ data, x, y, height = 180, color = "var(--c-series)", yFmt }: { data: any[]; x: string; y: string; height?: number; color?: string; yFmt?: (v: number) => string }) {
  return (
    <ResponsiveContainer width="100%" height={height}>
      <BarChart data={data} margin={{ top: 6, right: 6, left: 0, bottom: 0 }}>
        <CartesianGrid vertical={false} />
        <XAxis dataKey={x} {...AX} tickFormatter={(v) => (String(v).length === 10 ? fmt.day(v) : v)} minTickGap={16} />
        <YAxis {...AX} width={36} tickFormatter={yFmt} />
        <Bar dataKey={y} fill={color} radius={[4, 4, 0, 0]} isAnimationActive={false} />
        <Tooltip cursor={{ fill: "var(--c-band)" }} formatter={(v: any) => (yFmt ? yFmt(v) : v)} labelFormatter={(l) => (String(l).length === 10 ? fmt.dayLong(l) : l)} />
      </BarChart>
    </ResponsiveContainer>
  );
}
