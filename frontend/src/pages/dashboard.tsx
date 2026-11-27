import { keepPreviousData, useQuery } from "@tanstack/react-query"
import { format, parseISO } from "date-fns"
import { ActivityIcon, BanknoteIcon, ChevronRightIcon, PercentIcon, StoreIcon } from "lucide-react"
import * as React from "react"
import { Link, useNavigate } from "react-router"

import { PageHeader } from "@/components/app-shell"
import { ExportReportButton } from "@/components/export-report-dialog"
import { FilterBar } from "@/components/filter-bar"
import { Heatmap, HeatLegend, TipRow, type HeatScale } from "@/components/heatmap"
import { KpiCard } from "@/components/kpi"
import { GlowCard } from "@/components/motion"
import { ExpectedChart, ExpectedLegend } from "@/components/ops-charts"
import { ErrorState, StaleBanner } from "@/components/states"
import { Button } from "@/components/ui/button"
import { CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Skeleton } from "@/components/ui/skeleton"
import { useApi } from "@/lib/auth"
import { useFilterLink, useFilters } from "@/lib/filters"
import { fmtBigAmount, fmtInt, fmtMoney, fmtPercent } from "@/lib/format"
import type { OverviewData } from "@/lib/ops-types"
import { cn } from "cn"

/* ------------------------------------------------------------------ */
/* Overview (AI engine results)                                        */
/* ------------------------------------------------------------------ */

const LEVEL = {
  calm: { color: "var(--status-good)", title: "All quiet" },
  watch: { color: "var(--status-warning)", title: "Some merchants need a look" },
  incident: { color: "var(--status-critical)", title: "Action needed" },
} as const

const STATUS_COLOR: Record<string, string> = {
  Ongoing: "var(--status-critical)",
  Recovering: "var(--status-warning)",
  Resolved: "var(--status-good)",
}

function SituationBanner({ data }: { data: OverviewData }) {
  const link = useFilterLink()
  const level = LEVEL[data.situation.level]
  const detail = data.situation.details[0]
  return (
    <GlowCard index={0}>
      <CardContent className="flex flex-col gap-3 md:flex-row md:items-center md:justify-between">
        <div className="flex min-w-0 flex-col gap-1">
          <span className="inline-flex items-center gap-2 text-sm font-semibold">
            <span className="size-2.5 rounded-full" style={{ background: level.color }} aria-hidden />
            {level.title}
          </span>
          <p className="text-lg font-semibold tracking-tight">{data.situation.headline}</p>
          {detail && <p className="text-sm text-muted-foreground">{detail}</p>}
        </div>
        <Button size="sm" variant="outline" nativeButton={false} render={<Link to={link("/triage")} />} className="shrink-0">
          Triage queue
          <ChevronRightIcon data-icon="inline-end" />
        </Button>
      </CardContent>
    </GlowCard>
  )
}

function Kpis({ data }: { data: OverviewData }) {
  const { current: c, previous: p, change } = data.kpis
  const prev = `previous ${fmtInt(data.map.days.length)} days`
  const pct = (v: number | null | undefined) => (v === null || v === undefined ? null : v * 100)
  return (
    <section className="grid grid-cols-2 gap-4 lg:grid-cols-4" aria-label="Key indicators">
      <KpiCard index={1} icon={ActivityIcon} label="Transactions" value={c.transactions} format={fmtInt} change={pct(change.transactions)} previous={`${prev}: ${fmtInt(p.transactions)}`} />
      <KpiCard index={2} icon={BanknoteIcon} label="Accepted value" value={c.accepted_value} format={(v) => `${fmtBigAmount(v)} DZD`} change={pct(change.accepted_value)} goodDirection="up" previous={`${prev}: ${fmtBigAmount(p.accepted_value)} DZD`} />
      <KpiCard index={3} icon={PercentIcon} label="Rejection rate" value={c.rejection_rate} format={(v) => fmtPercent(v)} change={pct(change.rejection_rate)} goodDirection="down" previous={`${prev}: ${fmtPercent(p.rejection_rate)}`} hint="Share of payments rejected by the network or the bank." />
      <KpiCard index={4} icon={StoreIcon} label="Merchants with problems" value={c.merchants_affected} format={fmtInt} change={pct(change.merchants_affected)} goodDirection="down" previous={`${prev}: ${fmtInt(p.merchants_affected)}`} hint="Merchants with at least one day flagged as unusual by the AI engine." />
    </section>
  )
}

function NeedsAttention({ data }: { data: OverviewData }) {
  const link = useFilterLink()
  const open = data.priorities.filter((p) => p.status !== "Resolved").slice(0, 3)
  return (
    <GlowCard index={5} className="xl:col-span-5">
      <CardHeader>
        <CardTitle>Needs attention</CardTitle>
        <CardDescription>The most important open incidents</CardDescription>
        <CardAction>
          <Button variant="ghost" size="sm" nativeButton={false} render={<Link to={link("/triage")} />}>
            All
            <ChevronRightIcon data-icon="inline-end" />
          </Button>
        </CardAction>
      </CardHeader>
      <CardContent>
        {open.length === 0 ? (
          <p className="py-6 text-center text-sm text-muted-foreground">Nothing open: no incident needs action right now.</p>
        ) : (
          <ul className="flex flex-col divide-y">
            {open.map((p) => (
              <li key={p.incident_id}>
                <Link to={p.anomaly_ids[0] ? link(`/anomalies/${encodeURIComponent(p.anomaly_ids[0])}`) : link("/triage")} className="group flex items-center gap-3 py-3">
                  <span className="size-2.5 shrink-0 rounded-full" style={{ background: STATUS_COLOR[p.status] ?? "var(--muted-foreground)" }} aria-label={p.status} />
                  <span className="flex min-w-0 flex-1 flex-col">
                    <span className="truncate text-sm font-semibold group-hover:underline">{p.title}</span>
                    <span className="truncate text-xs text-muted-foreground">
                      {p.status} · {p.owner}
                    </span>
                  </span>
                  <span className="shrink-0 font-mono text-sm tabular-nums">{fmtMoney(p.impact_dzd)}</span>
                </Link>
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </GlowCard>
  )
}

function NetworkExpected({ data }: { data: OverviewData }) {
  return (
    <GlowCard index={6} className="xl:col-span-7">
      <CardHeader>
        <CardTitle>Network activity vs expected</CardTitle>
        <CardDescription>Transactions per day, all merchants</CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        <ExpectedLegend flaggedLabel="3+ merchants flagged" />
        <ExpectedChart
          className="h-64 w-full"
          flaggedLabel="Merchants flagged"
          points={data.daily.map((d) => ({ date: d.date, actual: d.actual, expected: d.expected, low: d.low, high: d.high, flagged: d.flagged_merchants >= 3, holiday: d.holiday, note: `${d.flagged_merchants}` }))}
        />
      </CardContent>
    </GlowCard>
  )
}

const SCORE_SCALE: HeatScale = { kind: "sequential", max: 100 }

function AnomalyMap({ data }: { data: OverviewData }) {
  const navigate = useNavigate()
  const link = useFilterLink()
  const [all, setAll] = React.useState(false)
  const { days, holidays } = data.map
  const affected = data.map.rows.filter((r) => r.days.some((c) => c?.flagged))
  const rows = all || affected.length === 0 ? data.map.rows : affected
  const every = days.length > 45 ? 7 : days.length > 21 ? 3 : 1
  return (
    <GlowCard index={7}>
      <CardHeader>
        <CardTitle>Anomaly map</CardTitle>
        <CardDescription>
          One square per merchant and day; darker = more unusual, outlined = flagged. A column of squares points to a shared cause, a row to one merchant. Click a square to see why.
        </CardDescription>
        <CardAction>
          <Button variant="ghost" size="sm" onClick={() => setAll((v) => !v)}>
            {all ? `Only merchants with problems (${affected.length})` : `Show all ${data.map.rows.length} merchants`}
          </Button>
        </CardAction>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        <HeatLegend scale={SCORE_SCALE} label="Anomaly score" stops={[{ value: 0, label: "0" }, { value: 50, label: "50" }, { value: 100, label: "100" }]} />
        <div className="overflow-x-auto">
          <div className="min-w-[640px]">
            <Heatmap
              label="Anomaly score per merchant and day"
              scale={SCORE_SCALE}
              rowLabelWidth={74}
              cellHeight={all ? 15 : 20}
              columnLabelEvery={every}
              highlightColumns={holidays}
              rows={rows.map((r) => ({ key: r.merchant_id, label: r.merchant_id }))}
              columns={days.map((d) => ({ key: d, label: format(parseISO(d), every > 1 ? "d MMM" : "d"), title: format(parseISO(d), "EEE d MMM") }))}
              onRowClick={(m) => navigate(link(`/merchants/${encodeURIComponent(m)}`))}
              cells={rows.map((r) =>
                r.days.map((c, i) => ({
                  value: c ? c.score : null,
                  outline: Boolean(c?.flagged),
                  onClick: c?.episode && c.flagged ? () => navigate(link(`/anomalies/${encodeURIComponent(c.episode as string)}`)) : undefined,
                  ariaLabel: c ? `${r.merchant_id} ${days[i]} score ${c.score}` : undefined,
                  tooltip: c ? (
                    <div className="flex flex-col gap-1">
                      <span className="font-semibold">
                        {r.merchant_id} · {format(parseISO(days[i]), "EEE d MMM")}
                      </span>
                      <TipRow label="Transactions" value={`${fmtInt(c.actual)} (usual ${fmtInt(c.expected)})`} />
                      {c.flagged ? <span className="font-medium">{c.signal}</span> : <span className="text-muted-foreground">Normal day</span>}
                      {holidays[days[i]] && <span className="text-muted-foreground">{holidays[days[i]]}</span>}
                    </div>
                  ) : undefined,
                }))
              )}
            />
          </div>
        </div>
      </CardContent>
    </GlowCard>
  )
}

export function DashboardPage() {
  const api = useApi()
  const { filters } = useFilters()
  const query = useQuery({
    queryKey: ["ops-overview", filters.start_date, filters.end_date, filters.merchant_category],
    queryFn: ({ signal }) => api.overview(filters, signal),
    placeholderData: keepPreviousData,
  })
  const d = query.data
  return (
    <>
      <PageHeader
        title="Network overview"
        description="How the payment network is doing and what needs attention"
        actions={<ExportReportButton />}
      >
        <FilterBar context={d?.context} hide={["merchant_id", "payment_channel", "transaction_status", "source_split"]} />
      </PageHeader>
      <StaleBanner query={query} />
      {query.isPending ? (
        <div className="flex flex-col gap-5">
          <Skeleton className="h-24 rounded-2xl" />
          <Skeleton className="h-32 rounded-2xl" />
          <Skeleton className="h-80 rounded-2xl" />
        </div>
      ) : query.isError && !d ? (
        <ErrorState error={query.error} onRetry={() => query.refetch()} />
      ) : (
        d && (
          <div className={cn("flex flex-col gap-5 transition-opacity", query.isFetching && "opacity-70")}>
            <SituationBanner data={d} />
            <Kpis data={d} />
            <section className="grid grid-cols-1 gap-5 xl:grid-cols-12">
              <NeedsAttention data={d} />
              <NetworkExpected data={d} />
            </section>
            <AnomalyMap data={d} />
          </div>
        )
      )}
    </>
  )
}
