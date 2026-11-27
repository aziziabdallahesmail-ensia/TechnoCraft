// Forecast chart for operators: past activity (neutral ink), the expected activity
// (slot 2) and its likely range. One measure, legend above, hover tooltip, and the
// page shows the same 7 days as day cards (table view).

import { format, parseISO } from "date-fns"
import { Area, CartesianGrid, ComposedChart, Line, ReferenceArea, ReferenceLine, XAxis, YAxis } from "recharts"

import { prefersReducedMotion } from "@/components/motion"
import { ChartContainer, ChartTooltip, ChartTooltipContent, type ChartConfig } from "@/components/ui/chart"
import { fmtAmount, fmtCompact, fmtInt } from "@/lib/format"
import type { ForecastData } from "@/lib/types"

export const EXPECTED_COLOR = "var(--chart-2)"
const PAST_COLOR = "var(--foreground)"
const FLAG_COLOR = "var(--status-critical)"

export function valueFmt(target: ForecastData["target"]) {
  return target === "amt_acc" ? (v: number | null | undefined) => `${fmtAmount(v ?? null)} DZD` : (v: number | null | undefined) => fmtInt(v ?? null)
}

function Row({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex w-full items-center justify-between gap-4">
      <span className="text-muted-foreground">{label}</span>
      <span className="font-mono font-medium text-foreground tabular-nums">{value}</span>
    </div>
  )
}

export function LegendItem({ color, label, shape = "line" }: { color: string; label: string; shape?: "line" | "dot" | "band" }) {
  return (
    <span className="inline-flex items-center gap-1.5 text-xs text-muted-foreground">
      {shape === "dot" ? (
        <span className="size-2.5 rounded-full" style={{ background: color }} />
      ) : shape === "band" ? (
        <span className="h-2.5 w-4 rounded-sm" style={{ background: color, opacity: 0.3 }} />
      ) : (
        <span className="w-4 border-t-2" style={{ borderColor: color }} />
      )}
      {label}
    </span>
  )
}

/** Last four weeks of activity, then the expected activity for the next 7 days with its likely range. */
export function ForecastChart({ data }: { data: ForecastData }) {
  const fmt = valueFmt(data.target)
  type Point = { date: string; actual?: number | null; flagged?: number | null; expected?: number | null; range?: [number, number] | null; bridge?: boolean }
  const rows: Point[] = data.history.map((h) => ({
    date: h.date,
    actual: h.actual,
    // network days almost always contain a flagged merchant: markers only make sense per merchant
    flagged: data.merchant_id && h.flagged ? h.actual : null,
  }))
  const last = rows[rows.length - 1]
  if (last && last.actual !== null && last.actual !== undefined) {
    // the expected line starts from today's value so the eye follows one path
    last.expected = last.actual
    last.range = [last.actual, last.actual]
    last.bridge = true
  }
  for (const f of data.forecast) rows.push({ date: f.date, expected: f.p50, range: [f.p10, f.p90] })
  const config = {
    actual: { label: "Past activity", color: PAST_COLOR },
    expected: { label: "Expected", color: EXPECTED_COLOR },
    range: { label: "Likely range", color: EXPECTED_COLOR },
    flagged: { label: "Unusual day", color: FLAG_COLOR },
  } satisfies ChartConfig
  const first = data.forecast[0]?.date
  const end = data.forecast[data.forecast.length - 1]?.date
  const reduced = prefersReducedMotion()
  return (
    <ChartContainer config={config} className="aspect-auto h-80 w-full">
      <ComposedChart data={rows} margin={{ left: 4, right: 16, top: 18 }} accessibilityLayer>
        <defs>
          <linearGradient id="fc-range" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor={EXPECTED_COLOR} stopOpacity={0.32} />
            <stop offset="100%" stopColor={EXPECTED_COLOR} stopOpacity={0.1} />
          </linearGradient>
          <linearGradient id="fc-past" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor={PAST_COLOR} stopOpacity={0.12} />
            <stop offset="100%" stopColor={PAST_COLOR} stopOpacity={0} />
          </linearGradient>
        </defs>
        <CartesianGrid vertical={false} strokeOpacity={0.5} />
        {first && end && (
          <ReferenceArea x1={first} x2={end} fill="var(--foreground)" fillOpacity={0.03} stroke="none" label={{ value: "Next 7 days", position: "insideTopRight", fill: "var(--muted-foreground)", fontSize: 11 }} />
        )}
        <XAxis dataKey="date" tickLine={false} axisLine={false} tickMargin={8} minTickGap={24} tickFormatter={(v: string) => format(parseISO(v), "d MMM")} />
        <YAxis tickLine={false} axisLine={false} width={52} tickFormatter={(v: number) => fmtCompact(v)} />
        {data.origin && <ReferenceLine x={data.origin} stroke="var(--muted-foreground)" strokeDasharray="4 4" label={{ value: "Today", position: "insideTopLeft", fill: "var(--muted-foreground)", fontSize: 11 }} />}
        <ChartTooltip
          content={
            <ChartTooltipContent
              hideIndicator
              labelFormatter={(_, payload) => {
                const d = payload?.[0]?.payload?.date as string | undefined
                return d ? format(parseISO(d), "EEEE d MMMM") : ""
              }}
              formatter={(value, name, item) => {
                const p = item.payload as Point
                if (p.bridge && name !== "actual") return null
                if (name === "flagged") return <Row label="Unusual day" value="yes" />
                if (name === "range") {
                  const [lo, hi] = value as unknown as [number, number]
                  return <Row label="Likely between" value={`${fmt(lo)} and ${fmt(hi)}`} />
                }
                return <Row label={name === "actual" ? "Actual" : "Expected"} value={fmt(value as number)} />
              }}
            />
          }
        />
        <Area dataKey="actual" type="monotone" stroke="none" fill="url(#fc-past)" isAnimationActive={false} tooltipType="none" />
        <Area dataKey="range" type="monotone" stroke="none" fill="url(#fc-range)" isAnimationActive={!reduced} />
        <Line dataKey="actual" type="monotone" stroke={PAST_COLOR} strokeWidth={2} dot={false} isAnimationActive={!reduced} />
        <Line dataKey="expected" type="monotone" stroke={EXPECTED_COLOR} strokeWidth={2.5} dot={{ r: 4, fill: EXPECTED_COLOR, stroke: "var(--card)", strokeWidth: 2 }} activeDot={{ r: 6 }} isAnimationActive={!reduced} />
        <Line dataKey="flagged" stroke="none" dot={{ r: 5, fill: FLAG_COLOR, stroke: "var(--card)", strokeWidth: 2 }} activeDot={false} isAnimationActive={false} />
      </ComposedChart>
    </ChartContainer>
  )
}
