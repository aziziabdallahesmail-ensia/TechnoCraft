import { useQuery } from "@tanstack/react-query"
import { BadgeCheckIcon, CalculatorIcon, CoinsIcon, RotateCcwIcon, ScaleIcon, SlidersHorizontalIcon } from "lucide-react"
import * as React from "react"

import { PageHeader } from "@/components/app-shell"
import { CountUp, GlowCard, StatTile } from "@/components/motion"
import { ErrorState } from "@/components/states"
import { Button } from "@/components/ui/button"
import { CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Skeleton } from "@/components/ui/skeleton"
import { useApi } from "@/lib/auth"
import { fmtInt, fmtMoney, fmtPercent } from "@/lib/format"
import type { ValueCaseInputs } from "@/lib/ops-types"
import { cn } from "cn"

// ------------------------------------------------------------------ model
interface Assumptions {
  incidentsPerYear: number
  lossPerDay: number // payment value lost or rejected per incident-day (DZD)
  unnoticedDays: number // how long an incident lasts when nobody notices it
  daysToFix: number // once an analyst is on it
  analystHours: number // per alert reviewed
  analystCost: number // DZD per hour
  feeRate: number // network revenue per DZD of payments
  churnRisk: number // chance a merchant leaves after an unresolved incident
  merchantYearValue: number // yearly payment value of one merchant (DZD)
}

interface Method {
  key: "none" | "naive" | "engine"
  label: string
  recall: number
  precision: number
  delay: number
}

function yearlyCost(a: Assumptions, m: Method) {
  const n = a.incidentsPerYear
  const caught = n * m.recall
  const missed = n - caught
  const lostDays = caught * (m.delay + a.daysToFix) + missed * a.unnoticedDays
  const revenueLost = lostDays * a.lossPerDay * a.feeRate
  const churn = missed * a.churnRisk * a.merchantYearValue * a.feeRate
  const alerts = m.precision > 0 ? caught / m.precision : 0
  const analyst = alerts * a.analystHours * a.analystCost
  return { total: revenueLost + churn + analyst, revenueLost, churn, analyst, caught, missed, falseAlarms: Math.max(0, alerts - caught) }
}

const FIELDS: { key: keyof Assumptions; label: string; hint: string; min: number; max: number; step: number; format: (v: number) => string }[] = [
  { key: "incidentsPerYear", label: "Incidents per year", hint: "Measured on the evaluation period, scaled to a year", min: 50, max: 1500, step: 10, format: fmtInt },
  { key: "lossPerDay", label: "Money at stake per incident-day", hint: "Payments lost or rejected while an incident lasts (measured average)", min: 5_000, max: 500_000, step: 5_000, format: fmtMoney },
  { key: "unnoticedDays", label: "Days an unnoticed incident lasts", hint: "Until the merchant calls or the problem fixes itself", min: 1, max: 30, step: 1, format: (v) => `${v} days` },
  { key: "daysToFix", label: "Days to fix once detected", hint: "Analyst + owner team reaction time", min: 0, max: 7, step: 0.5, format: (v) => `${v} days` },
  { key: "analystHours", label: "Analyst time per alert", hint: "Reviewing an alert, true or false", min: 0.25, max: 4, step: 0.25, format: (v) => `${v} h` },
  { key: "analystCost", label: "Analyst cost per hour", hint: "Loaded cost", min: 500, max: 10_000, step: 100, format: fmtMoney },
  { key: "feeRate", label: "Network revenue per DZD", hint: "Share of payment value the network earns", min: 0.001, max: 0.03, step: 0.001, format: (v) => fmtPercent(v, 1) },
  { key: "churnRisk", label: "Churn risk after a missed incident", hint: "Chance the merchant leaves", min: 0, max: 0.2, step: 0.005, format: (v) => fmtPercent(v, 1) },
  { key: "merchantYearValue", label: "Yearly payments of one merchant", hint: "Measured average", min: 1_000_000, max: 200_000_000, step: 1_000_000, format: fmtMoney },
]

function defaults(v: ValueCaseInputs): Assumptions {
  return {
    incidentsPerYear: Math.round(v.episodes_per_year),
    lossPerDay: Math.round(v.mean_impact_dzd / Math.max(v.mean_episode_days, 1) / 1000) * 1000,
    unnoticedDays: 7,
    daysToFix: 1,
    analystHours: 0.5,
    analystCost: 2_500,
    feeRate: 0.01,
    churnRisk: 0.03,
    merchantYearValue: Math.round((v.accepted_value_per_day * 365) / Math.max(v.merchants, 1) / 1_000_000) * 1_000_000,
  }
}

function methods(v: ValueCaseInputs): Method[] {
  const e = v.detection.engine
  const n = v.detection.three_sigma
  return [
    { key: "none", label: "No monitoring", recall: 0, precision: 1, delay: 0 },
    { key: "naive", label: "Simple 3-sigma rule", recall: n.recall ?? 0, precision: n.precision ?? 1, delay: n.mean_detection_delay_days ?? 1 },
    { key: "engine", label: "AI engine", recall: e.recall ?? 0, precision: e.precision ?? 1, delay: e.mean_detection_delay_days ?? 0 },
  ]
}

const METHOD_COLOR = { none: "var(--muted-foreground)", naive: "var(--chart-4)", engine: "var(--chart-1)" }

// ------------------------------------------------------------------ view
function Slider({ field, value, onChange }: { field: (typeof FIELDS)[number]; value: number; onChange: (v: number) => void }) {
  const id = `vc-${field.key}`
  return (
    <div className="flex flex-col gap-1.5">
      <div className="flex items-baseline justify-between gap-3">
        <label htmlFor={id} className="text-sm font-medium">
          {field.label}
        </label>
        <span className="font-mono text-sm font-semibold tabular-nums">{field.format(value)}</span>
      </div>
      <input id={id} type="range" min={field.min} max={field.max} step={field.step} value={value} onChange={(e) => onChange(Number(e.target.value))} className="w-full accent-[var(--chart-1)]" />
      <span className="text-xs text-muted-foreground">{field.hint}</span>
    </div>
  )
}

function CostBars({ rows }: { rows: { method: Method; cost: ReturnType<typeof yearlyCost> }[] }) {
  const max = Math.max(...rows.map((r) => r.cost.total), 1)
  return (
    <div className="flex flex-col gap-4">
      {rows.map((r, i) => (
        <div key={r.method.key} className="flex flex-col gap-1.5">
          <div className="flex items-baseline justify-between gap-3">
            <span className="flex items-center gap-2 text-sm font-semibold">
              <span className="size-2.5 rounded-sm" style={{ background: METHOD_COLOR[r.method.key] }} />
              {r.method.label}
            </span>
            <span className="font-mono text-base font-bold tabular-nums">{fmtMoney(r.cost.total)}</span>
          </div>
          <div className="flex h-4 w-full overflow-hidden rounded-md bg-foreground/8">
            {(
              [
                ["revenueLost", 1],
                ["churn", 0.7],
                ["analyst", 0.4],
              ] as const
            ).map(([k, o]) => (
              <div
                key={k}
                className="animate-grow-x h-full first:rounded-l-md"
                style={{ width: `${(r.cost[k] / max) * 100}%`, background: METHOD_COLOR[r.method.key], opacity: o, ["--i" as string]: i, marginRight: r.cost[k] > 0 ? 2 : 0 }}
                title={`${k === "revenueLost" ? "Revenue lost" : k === "churn" ? "Merchants lost" : "Analyst time"}: ${fmtMoney(r.cost[k])}`}
              />
            ))}
          </div>
          <span className="text-xs text-muted-foreground">
            {r.method.key === "none"
              ? "Every incident runs until someone notices."
              : `Catches ${fmtPercent(r.method.recall, 0)} of incidents · ${fmtInt(r.cost.falseAlarms)} false alarms a year`}
            {" · "}revenue lost {fmtMoney(r.cost.revenueLost)} · merchants lost {fmtMoney(r.cost.churn)} · analyst time {fmtMoney(r.cost.analyst)}
          </span>
        </div>
      ))}
      <div className="flex flex-wrap gap-4 text-xs text-muted-foreground">
        <span>Bar segments, darkest to lightest:</span>
        <span>revenue lost</span>
        <span>merchants lost (churn)</span>
        <span>analyst time</span>
      </div>
    </div>
  )
}

function Sensitivity({ a, m }: { a: Assumptions; m: Method[] }) {
  const saving = (x: Assumptions) => yearlyCost(x, m[0]).total - yearlyCost(x, m[2]).total
  const base = saving(a)
  const rows = FIELDS.map((f) => {
    const lo = saving({ ...a, [f.key]: Math.max(f.min, a[f.key] * 0.5) })
    const hi = saving({ ...a, [f.key]: Math.min(f.max, a[f.key] * 1.5) })
    return { f, lo: lo - base, hi: hi - base, span: Math.abs(hi - lo) }
  }).sort((x, y) => y.span - x.span)
  const max = Math.max(...rows.map((r) => Math.max(Math.abs(r.lo), Math.abs(r.hi))), 1)
  return (
    <div className="flex flex-col gap-2.5">
      {rows.map((r) => (
        <div key={r.f.key} className="grid grid-cols-[minmax(0,12rem)_1fr] items-center gap-3 text-sm">
          <span className="truncate text-muted-foreground" title={r.f.label}>
            {r.f.label}
          </span>
          <div className="relative h-5">
            <div className="absolute top-0 bottom-0 left-1/2 w-px bg-foreground/40" />
            {[r.lo, r.hi].map((v, i) => (
              <div
                key={i}
                className="absolute top-0.5 bottom-0.5 rounded-sm"
                style={{
                  left: v < 0 ? `${50 - (Math.abs(v) / max) * 50}%` : "50%",
                  width: `${(Math.abs(v) / max) * 50}%`,
                  background: v < 0 ? "var(--chart-5)" : "var(--chart-3)",
                }}
                title={`${i === 0 ? "−50%" : "+50%"}: savings ${v >= 0 ? "+" : "−"}${fmtMoney(Math.abs(v))}`}
              />
            ))}
          </div>
        </div>
      ))}
      <p className="text-xs text-muted-foreground">
        Each assumption is moved down and up by half (−50% / +50%). Longer bars = the savings depend more on that assumption. <span className="text-[var(--chart-3)]">Teal</span> = savings
        rise, <span className="text-[var(--chart-5)]">pink</span> = savings fall.
      </p>
    </div>
  )
}

export function ValueCasePage() {
  const api = useApi()
  const query = useQuery({ queryKey: ["ops-value-case"], queryFn: ({ signal }) => api.valueCase(signal), refetchInterval: false })
  const v = query.data
  const [a, setA] = React.useState<Assumptions | null>(null)
  const current = a ?? (v ? defaults(v) : null)
  const m = v ? methods(v) : []
  const rows = current ? m.map((method) => ({ method, cost: yearlyCost(current, method) })) : []
  const savingVsNone = rows.length ? rows[0].cost.total - rows[2].cost.total : null
  const savingVsNaive = rows.length ? rows[1].cost.total - rows[2].cost.total : null
  return (
    <>
      <PageHeader
        title="Value case"
        description="What the AI engine is worth in a year, compared with no monitoring and with a simple 3-sigma alert rule. Detection quality is measured; you set the business assumptions."
      />
      {query.isPending ? (
        <Skeleton className="h-96 w-full" />
      ) : query.isError ? (
        <ErrorState error={query.error} onRetry={() => query.refetch()} />
      ) : (
        v &&
        current && (
          <>
            <section className="grid grid-cols-2 gap-3 lg:grid-cols-4">
              <StatTile label="Yearly savings vs no monitoring" value={<CountUp value={savingVsNone} format={(x) => fmtMoney(x)} />} sub="estimated, with your assumptions" />
              <StatTile label="Yearly savings vs 3-sigma rule" value={<CountUp value={savingVsNaive} format={(x) => fmtMoney(x)} />} sub="same data, simpler alerts" />
              <StatTile
                label="Incidents caught"
                value={`${fmtPercent(v.detection.engine.recall, 0)} vs ${fmtPercent(v.detection.three_sigma.recall, 0)}`}
                sub="AI engine vs 3-sigma rule"
              />
              <StatTile
                label="Alerts that are real"
                value={`${fmtPercent(v.detection.engine.precision, 0)} vs ${fmtPercent(v.detection.three_sigma.precision, 0)}`}
                sub="AI engine vs 3-sigma rule"
              />
            </section>
            <section className="grid grid-cols-1 gap-5 xl:grid-cols-12">
              <GlowCard index={0} className="xl:col-span-7">
                <CardHeader>
                  <CardTitle className="flex items-center gap-2">
                    <CoinsIcon className="size-4 text-muted-foreground" />
                    Yearly cost of each way of working
                  </CardTitle>
                  <CardDescription>Revenue lost while incidents last, merchants who leave after a missed incident, and analyst time spent on alerts. Lower is better.</CardDescription>
                </CardHeader>
                <CardContent>
                  <CostBars rows={rows} />
                </CardContent>
              </GlowCard>
              <GlowCard index={1} className="xl:col-span-5">
                <CardHeader>
                  <CardTitle className="flex items-center gap-2">
                    <SlidersHorizontalIcon className="size-4 text-muted-foreground" />
                    Your assumptions
                  </CardTitle>
                  <CardDescription>Move a slider: every figure updates instantly.</CardDescription>
                  <CardAction>
                    <Button variant="ghost" size="sm" onClick={() => setA(null)} disabled={!a}>
                      <RotateCcwIcon data-icon="inline-start" />
                      Reset
                    </Button>
                  </CardAction>
                </CardHeader>
                <CardContent className="flex flex-col gap-4">
                  {FIELDS.map((f) => (
                    <Slider key={f.key} field={f} value={current[f.key]} onChange={(x) => setA({ ...current, [f.key]: x })} />
                  ))}
                </CardContent>
              </GlowCard>
            </section>
            <section className="grid grid-cols-1 gap-5 xl:grid-cols-12">
              <GlowCard index={2} className="xl:col-span-7">
                <CardHeader>
                  <CardTitle className="flex items-center gap-2">
                    <ScaleIcon className="size-4 text-muted-foreground" />
                    Which assumption matters most?
                  </CardTitle>
                  <CardDescription>Change in the yearly savings (AI engine vs no monitoring) when each assumption is halved or raised by half.</CardDescription>
                </CardHeader>
                <CardContent>
                  <Sensitivity a={current} m={m} />
                </CardContent>
              </GlowCard>
              <GlowCard index={3} className="xl:col-span-5">
                <CardHeader>
                  <CardTitle className="flex items-center gap-2">
                    <BadgeCheckIcon className="size-4 text-muted-foreground" />
                    What is measured, not assumed
                  </CardTitle>
                </CardHeader>
                <CardContent>
                  <ul className={cn("flex flex-col gap-2.5 text-sm")}>
                    <li>
                      <strong>{fmtInt(v.episodes_observed)}</strong> incidents in the {v.period.days}-day evaluation period on {v.merchants} merchants (≈ {fmtInt(v.episodes_per_year)} a year).
                    </li>
                    <li>
                      Typical incident: <strong>{v.mean_episode_days} days</strong>, <strong>{fmtMoney(v.mean_impact_dzd)}</strong> at stake on average (median {fmtMoney(v.median_impact_dzd)}).
                    </li>
                    <li>
                      The AI engine caught <strong>{fmtPercent(v.detection.engine.recall, 0)}</strong> of labelled incidents with <strong>{fmtPercent(v.detection.engine.precision, 0)}</strong> of
                      its alerts real; the 3-sigma rule caught {fmtPercent(v.detection.three_sigma.recall, 0)} with {fmtPercent(v.detection.three_sigma.precision, 0)} real.
                    </li>
                    <li>On merchants whose labels were hidden, the engine scored F1 {v.detection.engine.held_out_f1?.toFixed(2)} (1.00 = perfect).</li>
                    <li className="flex items-start gap-2 text-xs text-muted-foreground">
                      <CalculatorIcon className="mt-0.5 size-3.5 shrink-0" />
                      Detection rates measured on {v.detection.measured_on}. The calculator is an estimate to support a decision, not an accounting figure.
                    </li>
                  </ul>
                </CardContent>
              </GlowCard>
            </section>
          </>
        )
      )}
    </>
  )
}
