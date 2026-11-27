// Forecast charts. Colour encodes identity and is the same in every chart:
// actual activity = neutral ink, served ensemble = slot 2, its members = slots 3 and 4
// (validated together for colour-vision deficiency in light and dark), seasonal-naive
// baseline = muted dashed. Each chart has a legend and a hover tooltip, and the page
// has a table view of the 7 forecast days.

import { format, parseISO } from "date-fns"
import {
  Area,
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ComposedChart,
  LabelList,
  Line,
  LineChart,
  ReferenceArea,
  ReferenceLine,
  XAxis,
  YAxis,
} from "recharts"

import { prefersReducedMotion } from "@/components/motion"
import { ChartContainer, ChartTooltip, ChartTooltipContent, type ChartConfig } from "@/components/ui/chart"
import { fmtAmount, fmtCompact, fmtInt, fmtPercent } from "@/lib/format"
import type { ForecastCandidate, ForecastData, ForecastHorizon } from "@/lib/types"
import { cn } from "cn"

// ------------------------------------------------------------------ identity
export const MEMBER_META: Record<string, { label: string; short: string; color: string; kind: string }> = {
  transformer: { label: "Transformer (global, multi-quantile)", short: "Transformer", color: "var(--chart-3)", kind: "Deep learning · trained on this network" },
  timestral_zero_shot: { label: "Timestral-209M (zero-shot)", short: "Timestral-209M", color: "var(--chart-4)", kind: "Foundation model · no training on this data" },
  lightgbm_quantile: { label: "LightGBM quantile (explainer)", short: "LightGBM", color: "var(--muted-foreground)", kind: "Gradient boosting · used for SHAP drivers" },
}
export const ENSEMBLE_COLOR = "var(--chart-2)"
const ACTUAL_COLOR = "var(--foreground)"
const NAIVE_COLOR = "var(--muted-foreground)"
const FLAG_COLOR = "var(--status-critical)"

export function memberLabel(name: string) {
  return MEMBER_META[name]?.short ?? name.replace(/_/g, " ")
}

export function candidateLabel(name: string) {
  return name
    .split(" + ")
    .map((n) => MEMBER_META[n]?.short ?? n.replace(/_/g, " "))
    .join(" + ")
}

const day = (v: string) => format(parseISO(v), "d MMM")
const longDay = (v?: string) => (v ? format(parseISO(v), "EEE d MMM yyyy") : "")

function valueFmt(target: ForecastData["target"]) {
  return target === "amt_acc" ? (v: number | null) => `${fmtAmount(v)} DZD` : fmtInt
}

function Row({ label, value, color, dashed }: { label: string; value: string; color?: string; dashed?: boolean }) {
  return (
    <div className="flex w-full items-center justify-between gap-4">
      <span className="flex items-center gap-1.5 text-muted-foreground">
        {color && <span className={cn("inline-block h-0.5 w-3 rounded", dashed && "border-t-2 border-dashed bg-transparent")} style={dashed ? { borderColor: color } : { background: color }} />}
        {label}
      </span>
      <span className="font-mono font-medium text-foreground tabular-nums">{value}</span>
    </div>
  )
}

export function LegendChip({ color, label, dashed, active = true, onClick, shape = "line" }: { color: string; label: string; dashed?: boolean; active?: boolean; onClick?: () => void; shape?: "line" | "dot" | "band" }) {
  const swatch =
    shape === "dot" ? (
      <span className="size-2.5 rounded-full ring-2 ring-card" style={{ background: color }} />
    ) : shape === "band" ? (
      <span className="h-2.5 w-4 rounded-sm" style={{ background: color, opacity: 0.25 }} />
    ) : (
      <span className="w-4 border-t-2" style={{ borderColor: color, borderStyle: dashed ? "dashed" : "solid" }} />
    )
  const body = (
    <>
      {swatch}
      <span>{label}</span>
    </>
  )
  if (!onClick) return <span className="inline-flex items-center gap-1.5 text-xs text-muted-foreground">{body}</span>
  return (
    <button
      type="button"
      onClick={onClick}
      aria-pressed={active}
      className={cn(
        "inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs transition",
        active ? "bg-card text-foreground shadow-xs" : "border-dashed text-muted-foreground opacity-60 hover:opacity-100"
      )}
    >
      {body}
    </button>
  )
}

// ------------------------------------------------------------------ fan chart
/** Last four weeks of actual activity, then the ensemble forecast with its 80% band and members. */
export function FanChart({ data, showMembers }: { data: ForecastData; showMembers: Record<string, boolean> }) {
  const fmt = valueFmt(data.target)
  const members = (data.members ?? []).filter((m) => MEMBER_META[m])
  const lastActual = [...data.history].reverse().find((h) => h.actual !== null)
  type Row = Record<string, number | string | null | [number, number]>
  const rows: Row[] = data.history.map((h) => ({
    date: h.date,
    actual: h.actual,
    // network days almost always contain some flagged merchant: dots only make sense per merchant
    flagged: data.merchant_id && h.flagged ? h.actual : null,
    flaggedCount: h.flagged,
  }))
  // bridge: the forecast starts from the last observed value so the eye follows one line
  if (lastActual && rows.length) {
    const last = rows[rows.length - 1]
    last.p50 = lastActual.actual
    last.band = [lastActual.actual ?? 0, lastActual.actual ?? 0]
    for (const m of members) last[`m_${m}`] = lastActual.actual
  }
  for (const f of data.forecast) {
    const r: Row = { date: f.date, p50: f.p50, band: [f.p10, f.p90], alert: f.alert ?? null }
    for (const m of members) r[`m_${m}`] = f.members?.[m] ?? null
    rows.push(r)
  }
  const config: ChartConfig = {
    actual: { label: "Actual", color: ACTUAL_COLOR },
    p50: { label: "Ensemble forecast", color: ENSEMBLE_COLOR },
    band: { label: "80% range", color: ENSEMBLE_COLOR },
    flagged: { label: "Flagged anomaly day", color: FLAG_COLOR },
    ...Object.fromEntries(members.map((m) => [`m_${m}`, { label: MEMBER_META[m].short, color: MEMBER_META[m].color }])),
  }
  const first = data.forecast[0]?.date
  const lastDay = data.forecast[data.forecast.length - 1]?.date
  const reduced = prefersReducedMotion()
  return (
    <ChartContainer config={config} className="aspect-auto h-80 w-full">
      <ComposedChart data={rows} margin={{ left: 4, right: 16, top: 16 }} accessibilityLayer>
        <defs>
          <linearGradient id="fc-band" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor={ENSEMBLE_COLOR} stopOpacity={0.32} />
            <stop offset="100%" stopColor={ENSEMBLE_COLOR} stopOpacity={0.08} />
          </linearGradient>
          <linearGradient id="fc-actual" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor={ACTUAL_COLOR} stopOpacity={0.12} />
            <stop offset="100%" stopColor={ACTUAL_COLOR} stopOpacity={0} />
          </linearGradient>
        </defs>
        <CartesianGrid vertical={false} strokeOpacity={0.5} />
        {first && lastDay && <ReferenceArea x1={first} x2={lastDay} fill="var(--foreground)" fillOpacity={0.03} stroke="none" label={{ value: "Look-ahead", position: "insideTopRight", fill: "var(--muted-foreground)", fontSize: 11 }} />}
        <XAxis dataKey="date" tickLine={false} axisLine={false} tickMargin={8} minTickGap={24} tickFormatter={day} />
        <YAxis tickLine={false} axisLine={false} width={52} tickFormatter={(v: number) => fmtCompact(v)} />
        {data.origin && <ReferenceLine x={data.origin} stroke="var(--muted-foreground)" strokeDasharray="4 4" label={{ value: "Today", position: "insideTopLeft", fill: "var(--muted-foreground)", fontSize: 11 }} />}
        <ChartTooltip
          content={
            <ChartTooltipContent
              hideIndicator
              labelFormatter={(_, payload) => longDay(payload?.[0]?.payload?.date as string | undefined)}
              formatter={(value, name, item) => {
                const p = item.payload as Row
                if (name === "flagged") return <Row label="Flagged anomaly day" value="yes" color={FLAG_COLOR} />
                if (name === "band") {
                  if (!p.alert && p.date === data.origin) return null
                  const [lo, hi] = value as unknown as [number, number]
                  return <Row label="80% range" value={`${fmt(lo)} – ${fmt(hi)}`} />
                }
                if (p.date === data.origin && name !== "actual") return null
                const label = name === "actual" ? "Actual" : name === "p50" ? "Ensemble" : memberLabel(String(name).slice(2))
                const color = name === "actual" ? ACTUAL_COLOR : name === "p50" ? ENSEMBLE_COLOR : MEMBER_META[String(name).slice(2)]?.color
                return <Row label={label} value={fmt(value as number)} color={color} dashed={String(name).startsWith("m_")} />
              }}
            />
          }
        />
        <Area dataKey="actual" type="monotone" stroke="none" fill="url(#fc-actual)" isAnimationActive={false} legendType="none" tooltipType="none" />
        <Area dataKey="band" type="monotone" stroke="none" fill="url(#fc-band)" isAnimationActive={!reduced} connectNulls={false} />
        <Line dataKey="actual" type="monotone" stroke={ACTUAL_COLOR} strokeWidth={2} dot={false} connectNulls={false} isAnimationActive={!reduced} />
        {members.map((m) =>
          showMembers[m] ? (
            <Line key={m} dataKey={`m_${m}`} type="monotone" stroke={MEMBER_META[m].color} strokeWidth={2} strokeDasharray="2 4" dot={false} connectNulls={false} isAnimationActive={!reduced} />
          ) : null
        )}
        <Line dataKey="p50" type="monotone" stroke={ENSEMBLE_COLOR} strokeWidth={2.5} dot={{ r: 4, fill: ENSEMBLE_COLOR, stroke: "var(--card)", strokeWidth: 2 }} activeDot={{ r: 6 }} connectNulls={false} isAnimationActive={!reduced} />
        <Line dataKey="flagged" stroke="none" dot={{ r: 5, fill: FLAG_COLOR, stroke: "var(--card)", strokeWidth: 2 }} activeDot={false} isAnimationActive={false} />
      </ComposedChart>
    </ChartContainer>
  )
}

// ------------------------------------------------------------------ backtest
/** Out-of-sample check: what the model forecast for the test period vs what happened. */
export function BacktestChart({ data, showMembers, showNaive }: { data: ForecastData; showMembers: Record<string, boolean>; showNaive: boolean }) {
  const fmt = valueFmt(data.target)
  const members = (data.members ?? []).filter((m) => MEMBER_META[m])
  const rows = data.backtest.map((b) => ({
    date: b.date,
    actual: b.actual,
    p50: b.p50,
    band: b.p10 !== null && b.p90 !== null ? ([b.p10, b.p90] as [number, number]) : null,
    naive: b.naive,
    miss: b.actual !== null && b.p10 !== null && b.p90 !== null && (b.actual < b.p10 || b.actual > b.p90) ? b.actual : null,
    origin: b.origin,
    h: b.h,
    ...Object.fromEntries(members.map((m) => [`m_${m}`, b.members?.[m] ?? null])),
  }))
  const origins = [...new Set(rows.map((r) => r.origin))].sort().slice(1)
  const config: ChartConfig = {
    actual: { label: "Actual", color: ACTUAL_COLOR },
    p50: { label: "Ensemble forecast", color: ENSEMBLE_COLOR },
    band: { label: "80% range", color: ENSEMBLE_COLOR },
    naive: { label: "Seasonal naive", color: NAIVE_COLOR },
    miss: { label: "Outside the range", color: FLAG_COLOR },
    ...Object.fromEntries(members.map((m) => [`m_${m}`, { label: MEMBER_META[m].short, color: MEMBER_META[m].color }])),
  }
  const reduced = prefersReducedMotion()
  return (
    <ChartContainer config={config} className="aspect-auto h-72 w-full">
      <ComposedChart data={rows} margin={{ left: 4, right: 16, top: 16 }} accessibilityLayer>
        <CartesianGrid vertical={false} strokeOpacity={0.5} />
        <XAxis dataKey="date" tickLine={false} axisLine={false} tickMargin={8} minTickGap={24} tickFormatter={day} />
        <YAxis tickLine={false} axisLine={false} width={52} tickFormatter={(v: number) => fmtCompact(v)} />
        {origins.map((o) => (
          <ReferenceLine key={o} x={o} stroke="var(--border)" strokeDasharray="3 3" />
        ))}
        <ChartTooltip
          content={
            <ChartTooltipContent
              hideIndicator
              labelFormatter={(_, payload) => {
                const p = payload?.[0]?.payload as { date?: string; origin?: string; h?: number } | undefined
                return p ? `${longDay(p.date)} · forecast ${p.h} day${p.h === 1 ? "" : "s"} ahead` : ""
              }}
              formatter={(value, name) => {
                if (name === "miss") return <Row label="Outside the 80% range" value="yes" color={FLAG_COLOR} />
                if (name === "band") {
                  const [lo, hi] = value as unknown as [number, number]
                  return <Row label="80% range" value={`${fmt(lo)} – ${fmt(hi)}`} />
                }
                const n = String(name)
                const label = n === "actual" ? "Actual" : n === "p50" ? "Ensemble" : n === "naive" ? "Seasonal naive" : memberLabel(n.slice(2))
                const color = n === "actual" ? ACTUAL_COLOR : n === "p50" ? ENSEMBLE_COLOR : n === "naive" ? NAIVE_COLOR : MEMBER_META[n.slice(2)]?.color
                return <Row label={label} value={fmt(value as number)} color={color} dashed={n !== "actual" && n !== "p50"} />
              }}
            />
          }
        />
        <Area dataKey="band" type="monotone" stroke="none" fill={ENSEMBLE_COLOR} fillOpacity={0.16} isAnimationActive={!reduced} />
        {showNaive && <Line dataKey="naive" type="monotone" stroke={NAIVE_COLOR} strokeWidth={1.5} strokeDasharray="6 4" dot={false} isAnimationActive={!reduced} />}
        {members.map((m) =>
          showMembers[m] ? <Line key={m} dataKey={`m_${m}`} type="monotone" stroke={MEMBER_META[m].color} strokeWidth={2} strokeDasharray="2 4" dot={false} isAnimationActive={!reduced} /> : null
        )}
        <Line dataKey="actual" type="monotone" stroke={ACTUAL_COLOR} strokeWidth={2} dot={false} isAnimationActive={!reduced} />
        <Line dataKey="p50" type="monotone" stroke={ENSEMBLE_COLOR} strokeWidth={2.5} dot={false} activeDot={{ r: 5 }} isAnimationActive={!reduced} />
        <Line dataKey="miss" stroke="none" dot={{ r: 4.5, fill: FLAG_COLOR, stroke: "var(--card)", strokeWidth: 2 }} activeDot={false} isAnimationActive={false} />
      </ComposedChart>
    </ChartContainer>
  )
}

// ------------------------------------------------------------------ leaderboard
/** The benchmark that chose the served model: skill = WAPE ÷ seasonal naive (lower is better). */
export function LeaderboardChart({ items, limit = 12 }: { items: ForecastCandidate[]; limit?: number }) {
  const ranked = items.filter((c) => c.skill !== null)
  const shown = ranked.slice(0, limit)
  const naive = ranked.find((c) => c.name === "seasonal_naive")
  if (naive && !shown.includes(naive)) shown.push(naive)
  const rows = shown.map((c) => ({ ...c, label: `${c.rank}. ${candidateLabel(c.name)}`, value: c.skill }))
  const min = Math.min(...rows.map((r) => r.value ?? 1))
  const config = { value: { label: "Skill vs seasonal naive", color: ENSEMBLE_COLOR } } satisfies ChartConfig
  return (
    <ChartContainer config={config} className="aspect-auto w-full" style={{ height: rows.length * 34 + 24 }}>
      <BarChart data={rows} layout="vertical" margin={{ left: 0, right: 48, top: 0, bottom: 0 }} barCategoryGap={6} accessibilityLayer>
        <CartesianGrid horizontal={false} strokeOpacity={0.5} />
        <XAxis type="number" domain={[Math.max(0, Math.floor((min - 0.05) * 20) / 20), "auto"]} tickLine={false} axisLine={false} tickFormatter={(v: number) => v.toFixed(2)} />
        <YAxis type="category" dataKey="label" tickLine={false} axisLine={false} width={230} tick={{ fontSize: 11 }} interval={0} />
        <ReferenceLine x={1} stroke="var(--muted-foreground)" strokeDasharray="4 4" />
        <ChartTooltip
          cursor={{ fill: "var(--muted)", opacity: 0.4 }}
          content={
            <ChartTooltipContent
              hideIndicator
              labelFormatter={(_, payload) => candidateLabel(String(payload?.[0]?.payload?.name ?? ""))}
              formatter={(_, __, item) => {
                const c = item.payload as ForecastCandidate
                return (
                  <div className="flex w-full flex-col gap-1">
                    <Row label="Skill (training CV)" value={c.skill?.toFixed(3) ?? "—"} />
                    <Row label="WAPE, test period" value={fmtPercent(c.wape_test)} />
                    <Row label="WAPE, unseen merchants" value={fmtPercent(c.wape_unseen)} />
                    <Row label="80% range coverage" value={c.coverage80 === null ? "point forecast only" : fmtPercent(c.coverage80)} />
                  </div>
                )
              }}
            />
          }
        />
        <Bar dataKey="value" radius={[0, 4, 4, 0]} isAnimationActive={!prefersReducedMotion()}>
          {rows.map((r) => (
            <Cell key={r.name} fill={r.selected ? ENSEMBLE_COLOR : NAIVE_COLOR} fillOpacity={r.selected ? 1 : r.name === "seasonal_naive" ? 0.25 : 0.4} />
          ))}
          <LabelList dataKey="value" position="right" className="fill-foreground font-mono text-[11px]" formatter={(v: unknown) => (typeof v === "number" ? v.toFixed(3) : "")} />
        </Bar>
      </BarChart>
    </ChartContainer>
  )
}

// ------------------------------------------------------------------ ensemble vs members
export function MembersChart({ rows }: { rows: { key: string; label: string; wape: number; color: string; note: string }[] }) {
  const config = { wape: { label: "WAPE (test period)", color: ENSEMBLE_COLOR } } satisfies ChartConfig
  return (
    <ChartContainer config={config} className="aspect-auto w-full" style={{ height: rows.length * 40 + 24 }}>
      <BarChart data={rows} layout="vertical" margin={{ left: 0, right: 56, top: 0, bottom: 0 }} barCategoryGap={8} accessibilityLayer>
        <CartesianGrid horizontal={false} strokeOpacity={0.5} />
        <XAxis type="number" domain={[0, "auto"]} tickLine={false} axisLine={false} tickFormatter={(v: number) => `${Math.round(v * 100)}%`} />
        <YAxis type="category" dataKey="label" tickLine={false} axisLine={false} width={150} tick={{ fontSize: 12 }} interval={0} />
        <ChartTooltip
          cursor={{ fill: "var(--muted)", opacity: 0.4 }}
          content={
            <ChartTooltipContent
              hideIndicator
              labelFormatter={(_, payload) => String(payload?.[0]?.payload?.label ?? "")}
              formatter={(_, __, item) => (
                <div className="flex w-full flex-col gap-1">
                  <Row label="WAPE, test period" value={fmtPercent(item.payload.wape)} />
                  <span className="max-w-56 text-muted-foreground">{item.payload.note}</span>
                </div>
              )}
            />
          }
        />
        <Bar dataKey="wape" radius={[0, 4, 4, 0]} isAnimationActive={!prefersReducedMotion()}>
          {rows.map((r) => (
            <Cell key={r.key} fill={r.color} fillOpacity={r.key === "naive" ? 0.35 : 1} />
          ))}
          <LabelList dataKey="wape" position="right" className="fill-foreground font-mono text-[11px]" formatter={(v: unknown) => (typeof v === "number" ? fmtPercent(v) : "")} />
        </Bar>
      </BarChart>
    </ChartContainer>
  )
}

// ------------------------------------------------------------------ horizon
export function HorizonErrorChart({ items }: { items: ForecastHorizon[] }) {
  const rows = items.map((h) => ({ h: `D+${h.h}`, model: h.wape_model, naive: h.wape_naive, points: h.points }))
  const config = {
    model: { label: "Ensemble", color: ENSEMBLE_COLOR },
    naive: { label: "Seasonal naive", color: NAIVE_COLOR },
  } satisfies ChartConfig
  return (
    <ChartContainer config={config} className="aspect-auto h-56 w-full">
      <LineChart data={rows} margin={{ left: 4, right: 16, top: 12 }} accessibilityLayer>
        <CartesianGrid vertical={false} strokeOpacity={0.5} />
        <XAxis dataKey="h" tickLine={false} axisLine={false} tickMargin={8} />
        <YAxis tickLine={false} axisLine={false} width={40} domain={[0, "auto"]} tickFormatter={(v: number) => `${Math.round(v * 100)}%`} />
        <ChartTooltip
          content={
            <ChartTooltipContent
              hideIndicator
              labelFormatter={(_, payload) => `${payload?.[0]?.payload?.h} · ${fmtInt(payload?.[0]?.payload?.points)} merchant-days`}
              formatter={(value, name) => <Row label={name === "model" ? "Ensemble WAPE" : "Seasonal naive WAPE"} value={fmtPercent(value as number)} color={name === "model" ? ENSEMBLE_COLOR : NAIVE_COLOR} dashed={name === "naive"} />}
            />
          }
        />
        <Line dataKey="naive" stroke={NAIVE_COLOR} strokeWidth={2} strokeDasharray="6 4" dot={{ r: 3 }} isAnimationActive={!prefersReducedMotion()} />
        <Line dataKey="model" stroke={ENSEMBLE_COLOR} strokeWidth={2.5} dot={{ r: 4, fill: ENSEMBLE_COLOR, stroke: "var(--card)", strokeWidth: 2 }} isAnimationActive={!prefersReducedMotion()} />
      </LineChart>
    </ChartContainer>
  )
}

export function CoverageChart({ items }: { items: ForecastHorizon[] }) {
  const rows = items.map((h) => ({ h: `D+${h.h}`, coverage: h.coverage80, points: h.points }))
  const config = { coverage: { label: "Days inside the 80% range", color: ENSEMBLE_COLOR } } satisfies ChartConfig
  return (
    <ChartContainer config={config} className="aspect-auto h-56 w-full">
      <BarChart data={rows} margin={{ left: 4, right: 16, top: 20 }} barCategoryGap="28%" accessibilityLayer>
        <CartesianGrid vertical={false} strokeOpacity={0.5} />
        <XAxis dataKey="h" tickLine={false} axisLine={false} tickMargin={8} />
        <YAxis tickLine={false} axisLine={false} width={40} domain={[0, 1]} ticks={[0, 0.2, 0.4, 0.6, 0.8, 1]} tickFormatter={(v: number) => `${Math.round(v * 100)}%`} />
        <ReferenceLine y={0.8} stroke="var(--foreground)" strokeDasharray="4 4" />
        <ChartTooltip
          cursor={{ fill: "var(--muted)", opacity: 0.4 }}
          content={
            <ChartTooltipContent
              hideIndicator
              labelFormatter={(_, payload) => `${payload?.[0]?.payload?.h} · ${fmtInt(payload?.[0]?.payload?.points)} merchant-days`}
              formatter={(value) => <Row label="Inside the 80% range" value={fmtPercent(value as number)} />}
            />
          }
        />
        <Bar dataKey="coverage" fill={ENSEMBLE_COLOR} radius={[4, 4, 0, 0]} isAnimationActive={!prefersReducedMotion()}>
          <LabelList dataKey="coverage" position="top" className="fill-foreground font-mono text-[11px]" formatter={(v: unknown) => (typeof v === "number" ? `${Math.round(v * 100)}%` : "")} />
        </Bar>
      </BarChart>
    </ChartContainer>
  )
}

// ------------------------------------------------------------------ drivers
const UP = "var(--chart-3)"
const DOWN = "var(--chart-5)"

/** Signed drivers of one forecast day (TreeSHAP), as % effect on the forecast. */
export function DriversChart({ items }: { items: { label: string; effect: number; value: string }[] }) {
  const rows = items.map((d) => ({ ...d, display: `${d.effect >= 0 ? "+" : ""}${d.effect.toFixed(1)}%` }))
  const config = { effect: { label: "Effect on the forecast", color: UP } } satisfies ChartConfig
  return (
    <ChartContainer config={config} className="aspect-auto w-full" style={{ height: rows.length * 32 + 24 }}>
      <BarChart data={rows} layout="vertical" margin={{ left: 0, right: 48, top: 0, bottom: 0 }} barCategoryGap={6} stackOffset="sign" accessibilityLayer>
        <CartesianGrid horizontal={false} strokeOpacity={0.5} />
        <XAxis
          type="number"
          tickLine={false}
          axisLine={false}
          domain={[(lo: number) => Math.floor(Math.min(lo, 0) * 1.35 - 2), (hi: number) => Math.ceil(Math.max(hi, 0) * 1.2 + 2)]}
          tickFormatter={(v: number) => `${v > 0 ? "+" : ""}${Math.round(v)}%`}
        />
        <YAxis type="category" dataKey="label" tickLine={false} axisLine={false} width={170} tick={{ fontSize: 12 }} interval={0} />
        <ReferenceLine x={0} stroke="var(--foreground)" strokeOpacity={0.5} />
        <ChartTooltip
          cursor={{ fill: "var(--muted)", opacity: 0.4 }}
          content={
            <ChartTooltipContent
              hideIndicator
              labelFormatter={(_, payload) => String(payload?.[0]?.payload?.label ?? "")}
              formatter={(_, __, item) => (
                <div className="flex w-full flex-col gap-1">
                  <Row label="Effect on the forecast" value={item.payload.display} />
                  <Row label="Input value" value={item.payload.value} />
                </div>
              )}
            />
          }
        />
        <Bar dataKey="effect" radius={4} isAnimationActive={!prefersReducedMotion()}>
          {rows.map((r) => (
            <Cell key={r.label} fill={r.effect >= 0 ? UP : DOWN} />
          ))}
          <LabelList
            dataKey="display"
            content={(props) => {
              const { x = 0, y = 0, width = 0, height = 0, value } = props as { x?: number; y?: number; width?: number; height?: number; value?: string }
              const neg = String(value).startsWith("-")
              const end = neg ? Math.min(Number(x), Number(x) + Number(width)) : Math.max(Number(x), Number(x) + Number(width))
              return (
                <text x={neg ? end - 6 : end + 6} y={Number(y) + Number(height) / 2} dy={4} textAnchor={neg ? "end" : "start"} className="fill-foreground font-mono text-[11px]">
                  {value}
                </text>
              )
            }}
          />
        </Bar>
      </BarChart>
    </ChartContainer>
  )
}

export function ImportanceChart({ items }: { items: { label: string; mean_abs: number }[] }) {
  const config = { mean_abs: { label: "Mean |SHAP|", color: "var(--chart-3)" } } satisfies ChartConfig
  return (
    <ChartContainer config={config} className="aspect-auto w-full" style={{ height: items.length * 32 + 24 }}>
      <BarChart data={items} layout="vertical" margin={{ left: 0, right: 48, top: 0, bottom: 0 }} barCategoryGap={6} accessibilityLayer>
        <CartesianGrid horizontal={false} strokeOpacity={0.5} />
        <XAxis type="number" tickLine={false} axisLine={false} tickFormatter={(v: number) => v.toFixed(2)} />
        <YAxis type="category" dataKey="label" tickLine={false} axisLine={false} width={170} tick={{ fontSize: 12 }} interval={0} />
        <ChartTooltip cursor={{ fill: "var(--muted)", opacity: 0.4 }} content={<ChartTooltipContent hideIndicator formatter={(v) => <Row label="Mean |SHAP| (log scale)" value={(v as number).toFixed(3)} />} />} />
        <Bar dataKey="mean_abs" fill="var(--color-mean_abs)" radius={[0, 4, 4, 0]} isAnimationActive={!prefersReducedMotion()}>
          <LabelList dataKey="mean_abs" position="right" className="fill-foreground font-mono text-[11px]" formatter={(v: unknown) => (typeof v === "number" ? v.toFixed(3) : "")} />
        </Bar>
      </BarChart>
    </ChartContainer>
  )
}
