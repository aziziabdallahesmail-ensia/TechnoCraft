import { keepPreviousData, useQuery } from "@tanstack/react-query"
import { format, parseISO } from "date-fns"
import { ArrowRightIcon, ChevronRightIcon, ShieldAlertIcon, StoreIcon } from "lucide-react"
import * as React from "react"
import { Link, useNavigate } from "react-router"

import { AnomalyAttention } from "@/components/anomaly-attention"
import { PageHeader } from "@/components/app-shell"
import { BreakdownBars, StatusShare, TREND_METRICS, TrendChart, type TrendMetric } from "@/components/charts"
import { ExportReportButton } from "@/components/export-report-dialog"
import { FilterBar } from "@/components/filter-bar"
import { Delta } from "@/components/kpi"
import { CountUp, GlowCard, Meter, MiniBars, StatTile } from "@/components/motion"
import { EmptyState, ErrorState, QueryView, StaleBanner } from "@/components/states"
import { Button } from "@/components/ui/button"
import { CardAction, CardContent, CardDescription, CardFooter, CardHeader, CardTitle } from "@/components/ui/card"
import { Skeleton } from "@/components/ui/skeleton"
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group"
import { useApi } from "@/lib/auth"
import { useFilterLink, useFilters, useUrlState } from "@/lib/filters"
import { displayKey, fmtAmount, fmtBigAmount, fmtDate, fmtInt, fmtPercent, toNumber } from "@/lib/format"
import type { Dimension, Granularity, Summary, TrendPoint } from "@/lib/types"

/* ------------------------------------------------------------------ */
/* Shared trend card (also used on the merchant page)                  */
/* ------------------------------------------------------------------ */

export function TrendCard({
  title = "Activity over time",
  merchantId,
  highlight,
  index = 0,
  className,
}: {
  title?: string
  merchantId?: string
  highlight?: { start: string; end: string }
  index?: number
  className?: string
}) {
  const api = useApi()
  const { filters } = useFilters()
  const scoped = merchantId ? { ...filters, merchant_id: merchantId } : filters
  const [metric, setMetric] = useUrlState<TrendMetric>("metric", "transaction_count")
  const [granularity, setGranularity] = useUrlState<Granularity>("granularity", "daily")
  const trends = useQuery({
    queryKey: ["trends", scoped, granularity],
    queryFn: ({ signal }) => api.trends(scoped, granularity, signal),
    placeholderData: keepPreviousData,
  })
  const ctx = trends.data?.context.filters
  const days = ctx?.start_date && ctx?.end_date ? (parseISO(ctx.end_date).getTime() - parseISO(ctx.start_date).getTime()) / 86_400_000 + 1 : 0
  const hourlyAllowed = days > 0 && days <= 31

  return (
    <GlowCard index={index} className={className}>
      <CardHeader>
        <CardTitle>{title}</CardTitle>
        <CardDescription>
          {TREND_METRICS[metric].label} per {granularity === "hourly" ? "hour" : "day"} · Algiers time
        </CardDescription>
        <CardAction>
          <ToggleGroup variant="outline" size="sm" spacing={0} value={[granularity]} onValueChange={(v) => v[0] && setGranularity(v[0] as Granularity)} aria-label="Granularity">
            <ToggleGroupItem value="daily">Daily</ToggleGroupItem>
            <ToggleGroupItem value="hourly" disabled={!hourlyAllowed} title={hourlyAllowed ? undefined : "Hourly view needs a period of 31 days or less"}>
              Hourly
            </ToggleGroupItem>
          </ToggleGroup>
        </CardAction>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        <ToggleGroup variant="outline" size="sm" spacing={0} value={[metric]} onValueChange={(v) => v[0] && setMetric(v[0] as TrendMetric)} aria-label="Indicator" className="flex-wrap">
          {(Object.keys(TREND_METRICS) as TrendMetric[]).map((key) => (
            <ToggleGroupItem key={key} value={key}>
              {TREND_METRICS[key].label}
            </ToggleGroupItem>
          ))}
        </ToggleGroup>
        <StaleBanner query={trends} />
        <QueryView
          query={trends}
          loading={<Skeleton className="h-72 w-full rounded-xl" />}
          isEmpty={(data) => data.items.every((p) => p.transaction_count === 0)}
          empty={<EmptyState compact title="No activity in this period" description="Try a wider period or remove some filters." />}
        >
          {(data) => (
            <TrendChart
              key={`${metric}-${granularity}`}
              items={data.items}
              metric={metric}
              granularity={granularity === "hourly" && !hourlyAllowed ? "daily" : data.granularity}
              highlight={highlight}
              className="h-72 w-full"
            />
          )}
        </QueryView>
      </CardContent>
    </GlowCard>
  )
}

/* ------------------------------------------------------------------ */
/* Hero cards                                                          */
/* ------------------------------------------------------------------ */

function ActivityCard({ summary, daily, previous }: { summary: Summary; daily?: TrendPoint[]; previous?: string }) {
  const link = useFilterLink()
  const recent = (daily ?? []).slice(-14)
  const busiest = recent.reduce<TrendPoint | null>((best, p) => (!best || p.transaction_count > best.transaction_count ? p : best), null)
  return (
    <GlowCard index={0} className="xl:col-span-5">
      <CardHeader>
        <CardTitle>Transaction activity</CardTitle>
        <CardDescription>
          Daily transactions · {recent.length ? `${format(parseISO(recent[0].timestamp), "d MMM")} – ${format(parseISO(recent[recent.length - 1].timestamp), "d MMM")}` : "last 14 days"}
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-5">
        <div className="flex flex-wrap items-end gap-3">
          <span className="text-[2.6rem] leading-none font-bold tracking-tight">
            <CountUp value={summary.current.transaction_count} format={fmtInt} />
          </span>
          <Delta change={summary.change_percent.transaction_count} goodDirection="up" previous={previous} className="mb-1" />
        </div>
        {recent.length ? (
          <MiniBars
            values={recent.map((p) => p.transaction_count)}
            labels={recent.map((p) => format(parseISO(p.timestamp), "d"))}
            format={(v) => `${fmtInt(v)} tx`}
            height={170}
          />
        ) : (
          <Skeleton className="h-36 w-full rounded-xl" />
        )}
        <div className="grid grid-cols-2 gap-3">
          <StatTile
            label="Busiest day"
            value={busiest ? format(parseISO(busiest.timestamp), "EEE d MMM") : "—"}
            sub={busiest ? `${fmtInt(busiest.transaction_count)} transactions` : undefined}
          />
          <StatTile label="Active merchants" value={fmtInt(summary.current.active_merchants)} sub="with at least 1 transaction" />
        </div>
      </CardContent>
      <CardFooter className="mt-auto border-t-0 bg-transparent pb-5">
        <Button className="h-10 w-full text-sm font-semibold" nativeButton={false} render={<Link to={link("/transactions")} />}>
          Explore transactions
          <ArrowRightIcon data-icon="inline-end" />
        </Button>
      </CardFooter>
    </GlowCard>
  )
}

function ValueCard({ summary, previous }: { summary: Summary; previous?: string }) {
  const accepted = summary.current.transaction_count ? summary.current.accepted_count / summary.current.transaction_count : 0
  return (
    <GlowCard index={1} className="xl:col-span-3">
      <CardHeader>
        <CardTitle>Value processed</CardTitle>
        <CardDescription>Sum of transaction amounts</CardDescription>
      </CardHeader>
      <CardContent className="flex flex-1 flex-col gap-5">
        <div className="flex flex-col gap-2">
          <span className="text-[2.6rem] leading-none font-bold tracking-tight" title={fmtAmount(summary.current.total_amount)}>
            <CountUp value={toNumber(summary.current.total_amount)} format={fmtBigAmount} />
          </span>
          <span className="flex items-center gap-2 text-xs text-muted-foreground">
            <Delta change={summary.change_percent.total_amount} goodDirection="up" previous={previous} />
            vs previous period
          </span>
        </div>
        <div className="grid grid-cols-1 gap-3">
          <StatTile label="Average amount" value={fmtAmount(summary.current.average_amount)} sub={<Delta change={summary.change_percent.average_amount} previous={previous} />} />
          <StatTile label="Previous period" value={fmtBigAmount(summary.previous.total_amount)} sub={previous ?? "—"} />
        </div>
        <div className="mt-auto flex flex-col gap-2 rounded-xl bg-tile p-3.5">
          <div className="flex items-baseline justify-between text-sm">
            <span className="text-[0.7rem] font-semibold tracking-[0.08em] text-muted-foreground uppercase">Accepted</span>
            <span className="font-bold">{fmtPercent(accepted)}</span>
          </div>
          <Meter value={accepted} color="var(--chart-1)" />
          <span className="text-xs text-muted-foreground">
            {fmtInt(summary.current.accepted_count)} of {fmtInt(summary.current.transaction_count)} transactions
          </span>
        </div>
      </CardContent>
    </GlowCard>
  )
}

function RejectionCard({ summary, previous }: { summary: Summary; previous?: string }) {
  const api = useApi()
  const { filters, setFilters } = useFilters()
  const channels = useQuery({
    queryKey: ["breakdown", filters, "payment_channel"],
    queryFn: ({ signal }) => api.breakdown(filters, "payment_channel", {}, signal),
    placeholderData: keepPreviousData,
  })
  const rows = [...(channels.data?.items ?? [])].filter((c) => c.transaction_count > 0).sort((a, b) => (b.declined_rate ?? 0) - (a.declined_rate ?? 0))
  const max = Math.max(...rows.map((r) => r.declined_rate ?? 0), 0.0001)
  const rate = summary.current.declined_rate
  return (
    <GlowCard index={2} className="xl:col-span-4">
      <CardHeader>
        <CardTitle>Rejection watch</CardTitle>
        <CardDescription>Share of transactions declined, by payment channel</CardDescription>
      </CardHeader>
      <CardContent className="flex flex-1 flex-col gap-4">
        <div className="flex flex-wrap items-end gap-3">
          <span className="text-[2.6rem] leading-none font-bold tracking-tight">
            <CountUp value={rate} format={(v) => fmtPercent(v)} />
          </span>
          <Delta change={summary.change_percent.declined_rate} goodDirection="down" previous={previous} className="mb-1" />
          <span className="mb-1 text-xs text-muted-foreground">{fmtInt(summary.current.declined_count)} declined</span>
        </div>
        {channels.isPending ? (
          <Skeleton className="h-40 w-full rounded-xl" />
        ) : channels.isError && !channels.data ? (
          <ErrorState compact error={channels.error} onRetry={() => channels.refetch()} />
        ) : (
          <ul className="flex flex-col gap-2">
            {rows.slice(0, 5).map((row, index) => (
              <li key={row.key}>
                <button
                  type="button"
                  onClick={() => setFilters({ payment_channel: row.key })}
                  className="flex w-full flex-col gap-2 rounded-xl bg-tile p-3 text-left transition-colors hover:bg-accent focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                  title={`Filter the platform to ${displayKey(row.key)}`}
                >
                  <span className="flex items-baseline justify-between gap-2 text-sm">
                    <span className="truncate font-medium">{displayKey(row.key)}</span>
                    <span className="shrink-0 font-bold">{fmtPercent(row.declined_rate)}</span>
                  </span>
                  <Meter value={(row.declined_rate ?? 0) / max} color="var(--primary)" index={index} />
                  <span className="text-xs text-muted-foreground">
                    {fmtInt(row.declined_count)} of {fmtInt(row.transaction_count)} declined
                  </span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </GlowCard>
  )
}

/* ------------------------------------------------------------------ */
/* Lower row                                                           */
/* ------------------------------------------------------------------ */

function BreakdownCard({ index }: { index: number }) {
  const api = useApi()
  const { filters, setFilters } = useFilters()
  const [dimension, setDimension] = React.useState<Extract<Dimension, "payment_channel" | "merchant_category">>("merchant_category")
  const [metric, setMetric] = React.useState<TrendMetric>("transaction_count")
  const query = useQuery({
    queryKey: ["breakdown", filters, dimension],
    queryFn: ({ signal }) => api.breakdown(filters, dimension, {}, signal),
    placeholderData: keepPreviousData,
  })
  return (
    <GlowCard index={index} className="xl:col-span-6">
      <CardHeader>
        <CardTitle>Where activity comes from</CardTitle>
        <CardDescription>Click a bar to filter the whole platform</CardDescription>
        <CardAction>
          <ToggleGroup variant="outline" size="sm" spacing={0} value={[dimension]} onValueChange={(v) => v[0] && setDimension(v[0] as typeof dimension)} aria-label="Group by">
            <ToggleGroupItem value="merchant_category">Category</ToggleGroupItem>
            <ToggleGroupItem value="payment_channel">Channel</ToggleGroupItem>
          </ToggleGroup>
        </CardAction>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        <ToggleGroup variant="outline" size="sm" spacing={0} value={[metric]} onValueChange={(v) => v[0] && setMetric(v[0] as TrendMetric)} aria-label="Measure">
          <ToggleGroupItem value="transaction_count">Count</ToggleGroupItem>
          <ToggleGroupItem value="total_amount">Value</ToggleGroupItem>
          <ToggleGroupItem value="declined_rate">Rejection rate</ToggleGroupItem>
        </ToggleGroup>
        <QueryView query={query} loading={<Skeleton className="h-60 w-full rounded-xl" />} isEmpty={(d) => !d.items.length} empty={<EmptyState compact title="No activity" />}>
          {(data) => <BreakdownBars key={`${dimension}-${metric}`} items={data.items} metric={metric} onSelect={(key) => setFilters({ [dimension]: key })} />}
        </QueryView>
      </CardContent>
    </GlowCard>
  )
}

function OutcomesCard({ index }: { index: number }) {
  const api = useApi()
  const { filters } = useFilters()
  const query = useQuery({
    queryKey: ["breakdown", filters, "transaction_status"],
    queryFn: ({ signal }) => api.breakdown(filters, "transaction_status", {}, signal),
    placeholderData: keepPreviousData,
  })
  return (
    <GlowCard index={index} className="xl:col-span-4">
      <CardHeader>
        <CardTitle>Transaction outcomes</CardTitle>
        <CardDescription>How payments ended</CardDescription>
      </CardHeader>
      <CardContent>
        <QueryView query={query} loading={<Skeleton className="h-40 w-full rounded-xl" />} isEmpty={(d) => !d.items.length} empty={<EmptyState compact title="No activity" />}>
          {(data) => <StatusShare items={data.items} />}
        </QueryView>
      </CardContent>
    </GlowCard>
  )
}

function WatchlistCard({ index }: { index: number }) {
  const api = useApi()
  const { filters } = useFilters()
  const link = useFilterLink()
  const navigate = useNavigate()
  const query = useQuery({
    queryKey: ["breakdown", filters, "merchant_id"],
    queryFn: ({ signal }) => api.breakdown(filters, "merchant_id", { limit: 200 }, signal),
    placeholderData: keepPreviousData,
  })
  const rows = [...(query.data?.items ?? [])]
    .filter((m) => m.transaction_count >= 10)
    .sort((a, b) => (b.declined_rate ?? 0) - (a.declined_rate ?? 0))
    .slice(0, 6)
  return (
    <GlowCard index={index} className="xl:col-span-6">
      <CardHeader>
        <CardTitle>Merchant watchlist</CardTitle>
        <CardDescription>Highest rejection rates (merchants with ≥ 10 transactions)</CardDescription>
        <CardAction>
          <Button variant="outline" size="sm" nativeButton={false} render={<Link to={link("/merchants")} />}>
            All merchants
            <ChevronRightIcon data-icon="inline-end" />
          </Button>
        </CardAction>
      </CardHeader>
      <CardContent>
        <QueryView query={query} loading={<Skeleton className="h-64 w-full rounded-xl" />} isEmpty={() => rows.length === 0} empty={<EmptyState compact title="No merchant activity" />}>
          {() => (
            <ul className="flex flex-col divide-y divide-border">
              {rows.map((row, i) => {
                const to = link(`/merchants/${encodeURIComponent(row.key)}`, { merchant_id: null })
                return (
                  <li key={row.key} className="animate-rise" style={{ ["--i" as string]: i + 3 }}>
                    <button
                      type="button"
                      onClick={() => navigate(to)}
                      className="flex w-full items-center gap-3 rounded-lg py-2.5 text-left transition-colors hover:bg-tile focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                    >
                      <span className="flex size-10 shrink-0 items-center justify-center rounded-full bg-tile ring-1 ring-border">
                        <StoreIcon className="size-4" />
                      </span>
                      <span className="flex min-w-0 flex-1 flex-col">
                        <span className="truncate font-semibold">{row.key}</span>
                        <span className="truncate text-sm text-muted-foreground">
                          {fmtInt(row.transaction_count)} tx · {fmtBigAmount(row.total_amount)}
                        </span>
                      </span>
                      <span className="flex flex-col items-end">
                        <span className="font-bold text-[color:var(--status-critical)]">{fmtPercent(row.declined_rate)}</span>
                        <span className="text-xs text-muted-foreground">{fmtInt(row.declined_count)} declined</span>
                      </span>
                    </button>
                  </li>
                )
              })}
            </ul>
          )}
        </QueryView>
      </CardContent>
    </GlowCard>
  )
}

/* ------------------------------------------------------------------ */

export function DashboardPage() {
  const api = useApi()
  const { filters } = useFilters()
  const summary = useQuery({
    queryKey: ["summary", filters],
    queryFn: ({ signal }) => api.summary(filters, signal),
    placeholderData: keepPreviousData,
  })
  const daily = useQuery({
    queryKey: ["trends", filters, "daily"],
    queryFn: ({ signal }) => api.trends(filters, "daily", signal),
    placeholderData: keepPreviousData,
  })
  const s = summary.data
  const period = s ? `${fmtDate(s.context.filters.start_date)} – ${fmtDate(s.context.filters.end_date)}` : "…"
  const previous = s?.previous_period.start_date
    ? `${format(parseISO(s.previous_period.start_date), "d MMM")} – ${format(parseISO(s.previous_period.end_date as string), "d MMM")}`
    : undefined

  return (
    <>
      <PageHeader title="Network overview" description={`How SATIM merchants are doing · ${period}`} actions={<ExportReportButton />}>
        <FilterBar context={s?.context} />
      </PageHeader>
      <StaleBanner query={summary} />
      <AnomalyAttention />

      {summary.isPending ? (
        <div className="grid grid-cols-1 gap-5 md:grid-cols-2 xl:grid-cols-12">
          <Skeleton className="h-[30rem] rounded-2xl xl:col-span-5" />
          <Skeleton className="h-[30rem] rounded-2xl xl:col-span-3" />
          <Skeleton className="h-[30rem] rounded-2xl xl:col-span-4" />
        </div>
      ) : summary.isError && !s ? (
        <ErrorState error={summary.error} onRetry={() => summary.refetch()} />
      ) : s && !s.context.freshness.data_available ? (
        <EmptyState
          icon={ShieldAlertIcon}
          title="No processed transactions yet"
          description="The data pipeline is importing and cleaning the official dataset. This view fills in automatically."
        />
      ) : (
        s && (
          <>
            <section className="grid grid-cols-1 gap-5 md:grid-cols-2 xl:grid-cols-12" aria-label="Key indicators">
              <ActivityCard summary={s} daily={daily.data?.items} previous={previous} />
              <ValueCard summary={s} previous={previous} />
              <RejectionCard summary={s} previous={previous} />
            </section>
            <section className="grid grid-cols-1 gap-5 xl:grid-cols-12">
              <TrendCard index={3} className="xl:col-span-8" />
              <OutcomesCard index={4} />
            </section>
            <section className="grid grid-cols-1 gap-5 xl:grid-cols-12">
              <BreakdownCard index={5} />
              <WatchlistCard index={6} />
            </section>
          </>
        )
      )}
      <p className="text-xs text-muted-foreground">
        All figures are computed live by the backend from the cleaned dataset. Amounts have no currency field in the source data.
      </p>
    </>
  )
}
