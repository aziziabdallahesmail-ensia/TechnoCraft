// Chart building blocks (Recharts through shadcn's ChartContainer).
// One measure per chart (never dual axes); single-series charts use slot 1 blue,
// hovering always shows a tooltip, and every chart has a table view elsewhere
// (breakdown tables / transaction explorer).

import { format, parseISO } from "date-fns"
import { Area, AreaChart, Bar, BarChart, CartesianGrid, Cell, LabelList, XAxis, YAxis } from "recharts"

import { prefersReducedMotion } from "@/components/motion"
import { ChartContainer, ChartTooltip, ChartTooltipContent, type ChartConfig } from "@/components/ui/chart"
import { displayKey, fmtAmount, fmtCompact, fmtInt, fmtPercent, toNumber } from "@/lib/format"
import type { Granularity, GroupMetrics, TrendPoint } from "@/lib/types"

export type TrendMetric = "transaction_count" | "total_amount" | "declined_rate" | "average_amount" | "declined_count"

export const TREND_METRICS: Record<TrendMetric, { label: string; format: (v: number | null) => string; axis: (v: number) => string }> = {
  transaction_count: { label: "Transactions", format: fmtInt, axis: (v) => fmtCompact(v) },
  total_amount: { label: "Total value", format: fmtAmount, axis: (v) => fmtCompact(v) },
  average_amount: { label: "Average amount", format: fmtAmount, axis: (v) => fmtCompact(v) },
  declined_count: { label: "Rejected transactions", format: fmtInt, axis: (v) => fmtCompact(v) },
  declined_rate: { label: "Rejection rate", format: (v) => fmtPercent(v), axis: (v) => `${Math.round(v * 100)}%` },
}

export function TrendChart({
  items,
  metric,
  granularity,
  className = "h-64 w-full",
  highlight,
}: {
  items: TrendPoint[]
  metric: TrendMetric
  granularity: Granularity
  className?: string
  /** Optional ISO date range to shade (e.g. an anomaly period). */
  highlight?: { start: string; end: string }
}) {
  const spec = TREND_METRICS[metric]
  const reduced = prefersReducedMotion()
  const data = items.map((point) => ({
    timestamp: point.timestamp,
    value: toNumber(point[metric] as string | number | null),
    highlighted:
      highlight && point.timestamp.slice(0, 10) >= highlight.start && point.timestamp.slice(0, 10) <= highlight.end,
  }))
  const config = { value: { label: spec.label, color: "var(--chart-1)" } } satisfies ChartConfig
  const tick = (value: string) => format(parseISO(value), granularity === "hourly" ? "d MMM HH:mm" : "d MMM")
  return (
    <ChartContainer config={config} className={`aspect-auto ${className}`}>
      <AreaChart data={data} margin={{ left: 4, right: 12, top: 8 }} accessibilityLayer>
        <defs>
          <linearGradient id={`fill-${metric}`} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="var(--color-value)" stopOpacity={0.35} />
            <stop offset="95%" stopColor="var(--color-value)" stopOpacity={0} />
          </linearGradient>
        </defs>
        <CartesianGrid vertical={false} />
        <XAxis dataKey="timestamp" tickLine={false} axisLine={false} tickMargin={8} minTickGap={28} tickFormatter={tick} />
        <YAxis tickLine={false} axisLine={false} width={48} tickFormatter={spec.axis} />
        <ChartTooltip
          cursor
          content={
            <ChartTooltipContent
              indicator="line"
              labelFormatter={(_, payload) => {
                const ts = payload?.[0]?.payload?.timestamp as string | undefined
                return ts ? format(parseISO(ts), granularity === "hourly" ? "EEE d MMM yyyy, HH:00" : "EEE d MMM yyyy") : ""
              }}
              formatter={(value) => (
                <div className="flex w-full justify-between gap-4">
                  <span className="text-muted-foreground">{spec.label}</span>
                  <span className="font-mono font-medium tabular-nums">{spec.format(value as number | null)}</span>
                </div>
              )}
            />
          }
        />
        <Area
          dataKey="value"
          type="monotone"
          stroke="var(--color-value)"
          strokeWidth={2.5}
          fill={`url(#fill-${metric})`}
          connectNulls={false}
          dot={highlight ? (props) => {
            const { cx, cy, payload, index } = props as { cx: number; cy: number; payload: { highlighted?: boolean }; index: number }
            if (!payload.highlighted || cx == null || cy == null) return <g key={index} />
            return <circle key={index} cx={cx} cy={cy} r={4} fill="var(--status-critical)" stroke="var(--background)" strokeWidth={2} />
          } : false}
          activeDot={{ r: 5, strokeWidth: 2, stroke: "var(--background)" }}
          isAnimationActive={!reduced}
          animationDuration={1100}
          animationEasing="ease-out"
        />
      </AreaChart>
    </ChartContainer>
  )
}

/** Horizontal bars for a ranked breakdown (single measure, single color). */
export function BreakdownBars({
  items,
  metric = "transaction_count",
  limit = 8,
  onSelect,
  className,
}: {
  items: GroupMetrics[]
  metric?: TrendMetric
  limit?: number
  onSelect?: (key: string) => void
  className?: string
}) {
  const spec = TREND_METRICS[metric]
  const data = [...items]
    .map((item) => ({ key: item.key, value: toNumber(item[metric] as string | number | null) ?? 0 }))
    .sort((a, b) => b.value - a.value)
    .slice(0, limit)
  const config = { value: { label: spec.label, color: "var(--chart-1)" } } satisfies ChartConfig
  return (
    <ChartContainer config={config} className={`aspect-auto w-full ${className ?? ""}`} style={{ height: Math.max(140, data.length * 40 + 16) }}>
      <BarChart data={data} layout="vertical" margin={{ left: 0, right: 64 }} barCategoryGap={7} accessibilityLayer>
        <XAxis type="number" hide />
        <YAxis
          type="category"
          dataKey="key"
          tickLine={false}
          axisLine={false}
          width={170}
          tickFormatter={(raw: string) => {
            const value = displayKey(raw)
            return value.length > 24 ? `${value.slice(0, 23)}…` : value
          }}
        />
        <ChartTooltip
          cursor={false}
          content={
            <ChartTooltipContent
              hideIndicator
              formatter={(value, _name, item) => (
                <div className="flex w-full justify-between gap-4">
                  <span className="text-muted-foreground">{displayKey(item.payload.key)}</span>
                  <span className="font-mono font-medium tabular-nums">{spec.format(value as number)}</span>
                </div>
              )}
            />
          }
        />
        <Bar
          dataKey="value"
          fill="var(--color-value)"
          radius={6}
          isAnimationActive={!prefersReducedMotion()}
          animationDuration={900}
          animationEasing="ease-out"
          className={onSelect ? "cursor-pointer" : undefined}
          onClick={onSelect ? (entry) => onSelect((entry as unknown as { key: string }).key) : undefined}
        >
          {data.map((entry) => (
            <Cell key={entry.key} />
          ))}
          <LabelList dataKey="value" position="right" className="fill-foreground font-semibold" formatter={(v) => spec.axis(Number(v))} />
        </Bar>
      </BarChart>
    </ChartContainer>
  )
}

/** Accepted vs rejected vs other share as one segmented bar with a legend. */
export function StatusShare({ items }: { items: GroupMetrics[] }) {
  const total = items.reduce((sum, item) => sum + item.transaction_count, 0)
  if (!total) return null
  const color = (key: string, index: number) => {
    const k = key.toLowerCase()
    if (k === "accepted") return "var(--status-good)"
    if (k === "declined") return "var(--status-critical)"
    return `var(--chart-${(index % 3) + 3})`
  }
  return (
    <div className="flex flex-col gap-5">
      <div className="flex h-4 w-full gap-1" role="img" aria-label="Status share">
        {items.map((item, index) => (
          <div
            key={item.key}
            className="animate-grow-x h-full rounded-full"
            style={{ width: `${(item.transaction_count / total) * 100}%`, minWidth: 6, background: color(item.key, index), ["--i" as string]: index }}
            title={`${item.key}: ${fmtInt(item.transaction_count)}`}
          />
        ))}
      </div>
      <ul className="flex flex-col gap-2.5">
        {items.map((item, index) => (
          <li key={item.key} className="flex items-center gap-3 rounded-xl bg-tile px-3.5 py-3">
            <span className="size-3 shrink-0 rounded-full" style={{ background: color(item.key, index) }} />
            <span className="flex-1 truncate font-medium">{displayKey(item.key)}</span>
            <span className="font-bold tabular-nums">{fmtInt(item.transaction_count)}</span>
            <span className="w-14 text-right text-sm text-muted-foreground tabular-nums">{fmtPercent(item.transaction_count / total)}</span>
          </li>
        ))}
      </ul>
    </div>
  )
}
