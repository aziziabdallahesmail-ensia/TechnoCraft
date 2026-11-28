// Root cause, explained with SHAP. A surrogate model reproduces the engine's anomaly score from
// plain business indicators; exact TreeSHAP splits the score into each indicator's contribution
// (score points that add up from "a typical day" to the day's score). Drivers that raise the score
// are orange (slot 2), those that lower it teal (slot 3); recommendations cite the driver behind them.

import { format, parseISO } from "date-fns"
import { InfoIcon, SparklesIcon } from "lucide-react"
import * as React from "react"

import { Badge } from "@/components/ui/badge"
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip"
import type { AnomalyRootCause, RootDriver, RootExplanation, RootRecommendation, RootVerdict } from "@/lib/ops-types"
import { cn } from "cn"

const UP = "var(--chart-2)"
const DOWN = "var(--chart-3)"

export function VerdictBadge({ verdict, className }: { verdict: RootVerdict; className?: string }) {
  return (
    <Badge variant="outline" className={cn("gap-1.5 font-medium", className)} title={`${verdict.confidence} confidence`}>
      <SparklesIcon className="size-3" />
      {verdict.label}
    </Badge>
  )
}

/** Waterfall from a typical day to the anomaly score: one bar per indicator. */
export function ShapWaterfall({ item, max = 6 }: { item: RootExplanation; max?: number }) {
  const shown = item.drivers.slice(0, max)
  const rest = item.drivers.slice(max).reduce((s, d) => s + d.phi, 0)
  const rows: (RootDriver & { other?: boolean })[] = [...shown, ...(Math.abs(rest) >= 0.5 ? [{ label: "Other indicators", family: "calendar" as const, display: "", phi: rest, other: true }] : [])]
  const total = item.base + item.drivers.reduce((s, d) => s + d.phi, 0)
  const top = Math.max(100, total, item.base) * 1.02
  const pct = (v: number) => `${(Math.max(0, Math.min(v, top)) / top) * 100}%`
  let cum = item.base
  return (
    <div className="flex flex-col gap-1.5" role="list" aria-label="Contribution of each indicator to the anomaly score">
      <WaterRow label="A typical day" value={`${item.base.toFixed(0)}`} muted>
        <div className="absolute inset-y-1 rounded-sm bg-foreground/25" style={{ left: 0, width: pct(item.base) }} />
      </WaterRow>
      {rows.map((d, i) => {
        const from = cum
        cum += d.phi
        const lo = Math.min(from, cum)
        const width = Math.abs(d.phi)
        return (
          <WaterRow key={`${d.label}-${i}`} label={d.label} sub={d.display} value={`${d.phi >= 0 ? "+" : "−"}${Math.abs(d.phi).toFixed(1)}`} muted={d.other}>
            <div
              className="animate-grow-x absolute inset-y-1 rounded-sm"
              style={{ left: pct(lo), width: `max(2px, ${(width / top) * 100}%)`, background: d.other ? "var(--muted-foreground)" : d.phi >= 0 ? UP : DOWN, opacity: d.other ? 0.5 : 1, ["--i" as string]: i }}
            />
          </WaterRow>
        )
      })}
      <WaterRow label="Anomaly score" value={total.toFixed(0)} strong>
        <div className="absolute inset-y-1 rounded-sm bg-foreground" style={{ left: 0, width: pct(total) }} />
      </WaterRow>
    </div>
  )
}

function WaterRow({ label, sub, value, children, muted, strong }: { label: string; sub?: string; value: string; children: React.ReactNode; muted?: boolean; strong?: boolean }) {
  return (
    <div role="listitem" className="grid grid-cols-[minmax(0,15rem)_1fr_3.5rem] items-center gap-3">
      <div className="flex min-w-0 flex-col leading-tight">
        <span className={cn("truncate text-sm", muted && "text-muted-foreground", strong && "font-semibold")}>{label}</span>
        {sub && <span className="truncate text-xs text-muted-foreground">{sub}</span>}
      </div>
      <div className="relative h-6 rounded-sm bg-foreground/[0.04]">{children}</div>
      <span className={cn("text-right font-mono text-sm tabular-nums", muted && "text-muted-foreground", strong && "font-bold")}>{value}</span>
    </div>
  )
}

export function Recommendations({ items, compact = false }: { items: RootRecommendation[]; compact?: boolean }) {
  return (
    <ol className="flex flex-col gap-3">
      {items.map((r, i) => (
        <li key={r.action} className="flex gap-3">
          <span className="flex size-6 shrink-0 items-center justify-center rounded-full bg-foreground text-xs font-bold text-background">{i + 1}</span>
          <div className="flex min-w-0 flex-col gap-0.5">
            <span className={cn("font-medium", compact ? "text-sm" : "text-[0.95rem]")}>{r.action}</span>
            <span className="text-xs text-muted-foreground">
              {r.owner} · because {r.because.charAt(0).toLowerCase() + r.because.slice(1)}
            </span>
          </div>
        </li>
      ))}
    </ol>
  )
}

/** Compact driver list (for lists and incident cards): the strongest indicators pushing the score up. */
export function TopDrivers({ drivers, max = 3 }: { drivers: RootDriver[]; max?: number }) {
  const shown = drivers.filter((d) => d.phi > 0).slice(0, max)
  const top = Math.max(...shown.map((d) => d.phi), 1)
  return (
    <ul className="flex flex-col gap-2">
      {shown.map((d) => (
        <li key={d.label} className="grid grid-cols-[minmax(0,1fr)_6rem_3rem] items-center gap-3 text-sm">
          <span className="min-w-0 truncate">
            {d.label} <span className="text-muted-foreground">· {d.display}</span>
          </span>
          <span className="h-1.5 overflow-hidden rounded-full bg-foreground/10">
            <span className="block h-full rounded-full" style={{ width: `${(d.phi / top) * 100}%`, background: UP }} />
          </span>
          <span className="text-right font-mono text-xs text-muted-foreground tabular-nums">+{d.phi.toFixed(0)}</span>
        </li>
      ))}
    </ul>
  )
}

function FamilyShares({ verdict, families }: { verdict: RootVerdict; families: Record<string, string> }) {
  const entries = Object.entries(verdict.shares).filter(([, v]) => (v ?? 0) >= 0.03)
  return (
    <div className="flex flex-col gap-1.5">
      <div className="flex h-2 overflow-hidden rounded-full bg-foreground/10">
        {entries.map(([k, v], i) => (
          <span key={k} className="h-full" style={{ width: `${(v ?? 0) * 100}%`, background: k === verdict.family ? "var(--foreground)" : "var(--muted-foreground)", opacity: k === verdict.family ? 0.9 : 0.35 - i * 0.05, marginRight: 2 }} />
        ))}
      </div>
      <div className="flex flex-wrap gap-x-3 text-xs text-muted-foreground">
        {entries.map(([k, v]) => (
          <span key={k} className={cn(k === verdict.family && "font-medium text-foreground")}>
            {families[k] ?? k} {Math.round((v ?? 0) * 100)}%
          </span>
        ))}
      </div>
    </div>
  )
}

export function RootCausePanel({ data }: { data: AnomalyRootCause }) {
  const flaggedDays = Object.values(data.days).filter((d) => d.flagged)
  const [day, setDay] = React.useState<string | null>(null)
  const item: RootExplanation = day ? data.days[day] : data.episode
  const fid = data.model.fidelity
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex flex-wrap items-center gap-2">
          <SparklesIcon className="size-4 text-muted-foreground" />
          Root cause
        </CardTitle>
        <CardDescription>What made this {day ? "day" : "episode"} unusual, in business terms, and what to do about it.</CardDescription>
        <CardAction>
          <Tooltip>
            <TooltipTrigger className="inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground">
              <InfoIcon className="size-3.5" />
              How this works
            </TooltipTrigger>
            <TooltipContent className="max-w-80">
              An explainer model learns to reproduce the AI engine's score from plain indicators (volume, rejections, amounts, network context…). SHAP then splits each day's score into
              the contribution of every indicator, in score points. Faithfulness on merchants it never saw: R² {fid.r2.toFixed(2)}, same flag decision {Math.round(fid.flag_agreement * 100)}% of
              the time.
            </TooltipContent>
          </Tooltip>
        </CardAction>
      </CardHeader>
      <CardContent className="flex flex-col gap-6">
        {flaggedDays.length > 1 && (
          <div className="flex flex-wrap gap-1.5" role="tablist" aria-label="Explain the whole episode or one day">
            {[null, ...flaggedDays.map((d) => d.date as string)].map((d) => (
              <button
                key={d ?? "all"}
                role="tab"
                aria-selected={day === d}
                onClick={() => setDay(d)}
                className={cn("rounded-full border px-3 py-1 text-xs transition", day === d ? "border-foreground bg-foreground text-background" : "text-muted-foreground hover:text-foreground")}
              >
                {d ? format(parseISO(d), "EEE d MMM") : "Whole episode"}
              </button>
            ))}
          </div>
        )}
        <div className="grid grid-cols-1 gap-8 xl:grid-cols-[1.15fr_1fr]">
          <div className="flex flex-col gap-4">
            <div className="flex flex-col gap-2">
              <span className="text-[0.7rem] font-semibold tracking-[0.08em] text-muted-foreground uppercase">Most likely cause</span>
              <div className="flex flex-wrap items-baseline gap-2">
                <span className="text-xl font-semibold tracking-tight">{item.verdict.label}</span>
                <span className="text-sm text-muted-foreground">· {item.verdict.confidence.toLowerCase()} confidence</span>
              </div>
              <FamilyShares verdict={item.verdict} families={data.model.families} />
              {data.incident && !day && <p className="text-sm text-muted-foreground">Part of a network incident: many merchants were hit the same way on the same day.</p>}
            </div>
            <div className="flex flex-col gap-2">
              <span className="text-[0.7rem] font-semibold tracking-[0.08em] text-muted-foreground uppercase">What to do</span>
              <Recommendations items={item.recommendations} />
            </div>
          </div>
          <div className="flex flex-col gap-3">
            <div className="flex items-center justify-between gap-2">
              <span className="text-[0.7rem] font-semibold tracking-[0.08em] text-muted-foreground uppercase">Why · contribution to the score</span>
              <span className="flex items-center gap-3 text-xs text-muted-foreground">
                <span className="inline-flex items-center gap-1">
                  <span className="size-2 rounded-sm" style={{ background: UP }} /> raises
                </span>
                <span className="inline-flex items-center gap-1">
                  <span className="size-2 rounded-sm" style={{ background: DOWN }} /> lowers
                </span>
              </span>
            </div>
            <ShapWaterfall item={item} />
          </div>
        </div>
      </CardContent>
    </Card>
  )
}
