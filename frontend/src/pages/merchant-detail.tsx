import { keepPreviousData, useQuery } from "@tanstack/react-query"
import { format, parseISO } from "date-fns"
import { ActivityIcon, ArrowLeftRightIcon, BanknoteIcon, CalendarIcon, ChevronRightIcon, ClockIcon, DownloadIcon, GridIcon, PercentIcon, SirenIcon } from "lucide-react"
import { Link, useNavigate, useParams } from "react-router"

import { PageHeader } from "@/components/app-shell"
import { CriticalityBadge } from "@/components/badges"
import { FilterBar } from "@/components/filter-bar"
import { Heatmap, HeatLegend, TipRow, type HeatScale } from "@/components/heatmap"
import { KpiCard } from "@/components/kpi"
import { MerchantProfilePanel } from "@/components/merchant-profile"
import { GlowCard } from "@/components/motion"
import { ExpectedChart, ExpectedLegend } from "@/components/ops-charts"
import { ErrorState, StaleBanner } from "@/components/states"
import { Badge } from "@/components/ui/badge"
import { Breadcrumb, BreadcrumbItem, BreadcrumbLink, BreadcrumbList, BreadcrumbPage, BreadcrumbSeparator } from "@/components/ui/breadcrumb"
import { Button } from "@/components/ui/button"
import { CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Skeleton } from "@/components/ui/skeleton"
import { useApi } from "@/lib/auth"
import { useFilterLink, useFilters, useScreenLink } from "@/lib/filters"
import { fmtBigAmount, fmtDate, fmtInt, fmtMoney, fmtPercent } from "@/lib/format"
import type { MerchantOps } from "@/lib/ops-types"
import type { Criticality } from "@/lib/types"
import { HEALTH_COLOR, HealthRing } from "@/pages/merchants"

function Episodes({ data }: { data: MerchantOps }) {
  const link = useFilterLink()
  return (
    <GlowCard index={2} className="xl:col-span-5">
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <SirenIcon className="size-4 text-muted-foreground" />
          Unusual episodes
        </CardTitle>
        <CardDescription>Consecutive flagged days, newest first, with what happened and who handles it.</CardDescription>
      </CardHeader>
      <CardContent>
        {data.episodes.length === 0 ? (
          <p className="text-sm text-muted-foreground">No unusual activity in this period: this merchant behaved as expected.</p>
        ) : (
          <ul className="flex flex-col gap-2.5">
            {data.episodes.map((e) => (
              <li key={e.anomaly_id}>
                <Link to={link(`/anomalies/${encodeURIComponent(e.anomaly_id)}`)} className="group flex flex-col gap-1.5 rounded-xl bg-tile p-3 transition hover:ring-1 hover:ring-border">
                  <span className="flex flex-wrap items-center gap-2">
                    <CriticalityBadge value={e.criticality as Criticality} />
                    <span className="text-sm font-semibold group-hover:underline">{e.type}</span>
                    <span className="text-xs text-muted-foreground">
                      {e.start === e.end ? fmtDate(e.start) : `${format(parseISO(e.start), "d MMM")} – ${fmtDate(e.end)}`} · {e.days} day{e.days === 1 ? "" : "s"}
                    </span>
                  </span>
                  {e.headline && <span className="text-sm text-muted-foreground">{e.headline}</span>}
                  <span className="flex flex-wrap gap-x-3 text-xs text-muted-foreground">
                    <span>Owner: {e.owner}</span>
                    {e.impact_dzd ? <span>Impact ≈ {fmtMoney(e.impact_dzd)}</span> : null}
                    {e.network_incident && <span className="text-[var(--status-warning)]">Part of a network incident</span>}
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </GlowCard>
  )
}

function HourDayMap({ data }: { data: MerchantOps }) {
  const hd = data.hour_day
  if (!hd) return null
  const max = Math.max(...hd.hours.flat(), 1)
  const scale: HeatScale = { kind: "sequential", max, color: "var(--chart-1)" }
  const every = hd.days.length > 45 ? 7 : hd.days.length > 21 ? 3 : 1
  const flagged = new Set(data.daily.filter((d) => d.flagged).map((d) => d.date))
  return (
    <GlowCard index={4}>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <ClockIcon className="size-4 text-muted-foreground" />
          Daily rhythm · hour × day
        </CardTitle>
        <CardDescription>
          Payments per hour (rows) and day (columns): it shows when this merchant usually trades. An <strong className="text-foreground">empty column</strong> means a day without any payment;
          an empty band of rows means hours that went quiet.
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        <HeatLegend scale={scale} label="Payments in the hour" stops={[{ value: 0, label: "0" }, { value: max / 2, label: fmtInt(max / 2) }, { value: max, label: fmtInt(max) }]} />
        <div className="overflow-x-auto">
          <div className="min-w-[640px]">
            <Heatmap
              label="Payments per hour and day"
              scale={scale}
              rowLabelWidth={34}
              cellHeight={11}
              columnLabelEvery={every}
              highlightColumns={Object.fromEntries([...flagged].map((d) => [d, "Flagged day"]))}
              rows={Array.from({ length: 24 }, (_, h) => ({ key: String(h), label: h % 3 === 0 ? `${h}h` : "" }))}
              columns={hd.days.map((d) => ({ key: d, label: format(parseISO(d), every > 1 ? "d MMM" : "d"), title: format(parseISO(d), "EEE d MMM") }))}
              cells={hd.hours.map((line, h) =>
                line.map((n, i) => ({
                  value: n,
                  tooltip: (
                    <div className="flex flex-col gap-1">
                      <span className="font-semibold">
                        {format(parseISO(hd.days[i]), "EEE d MMM")} · {String(h).padStart(2, "0")}:00
                      </span>
                      <TipRow label="Payments" value={fmtInt(n)} />
                      {flagged.has(hd.days[i]) && <span className="text-[var(--status-critical)]">Flagged day</span>}
                    </div>
                  ),
                }))
              )}
            />
          </div>
        </div>
        <p className="text-xs text-muted-foreground">Dates in orange are days the AI engine flagged for this merchant.</p>
      </CardContent>
    </GlowCard>
  )
}

function Outlook({ merchantId }: { merchantId: string }) {
  const api = useApi()
  const query = useQuery({ queryKey: ["forecast", "n_tx", merchantId], queryFn: ({ signal }) => api.forecast("n_tx", merchantId, signal), retry: false, refetchInterval: false })
  const fc = query.data
  const total = fc ? fc.forecast.reduce((s, f) => s + f.p50, 0) : null
  const max = fc ? Math.max(...fc.forecast.map((f) => f.p90), 1) : 1
  return (
    <GlowCard index={3} className="xl:col-span-3">
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <CalendarIcon className="size-4 text-muted-foreground" />
          Next 7 days
        </CardTitle>
        <CardDescription>Expected transactions (bar) and likely range (thin line).</CardDescription>
        <CardAction>
          <Button variant="ghost" size="sm" nativeButton={false} render={<Link to={`/forecast?merchant=${encodeURIComponent(merchantId)}`} />}>
            Details
            <ChevronRightIcon data-icon="inline-end" />
          </Button>
        </CardAction>
      </CardHeader>
      <CardContent>
        {!fc ? (
          <p className="text-sm text-muted-foreground">{query.isPending ? "Loading…" : "The forecast is not available yet."}</p>
        ) : (
          <div className="flex flex-col gap-3">
            <span className="text-2xl font-bold tabular-nums">
              ≈ {fmtInt(total)} <span className="text-sm font-normal text-muted-foreground">transactions expected</span>
            </span>
            <div className="flex h-28 items-end gap-1.5">
              {fc.forecast.map((f, i) => (
                <div key={f.date} className="group relative flex h-full flex-1 flex-col items-center justify-end" title={`${format(parseISO(f.date), "EEE d MMM")}: ${fmtInt(f.p50)} (likely ${fmtInt(f.p10)}–${fmtInt(f.p90)})`}>
                  <div className="absolute w-0.5 rounded bg-foreground/25" style={{ bottom: `${(f.p10 / max) * 100}%`, height: `${((f.p90 - f.p10) / max) * 100}%` }} />
                  <div className="animate-grow-y relative w-full rounded-md" style={{ height: `${(f.p50 / max) * 100}%`, background: "var(--chart-2)", opacity: 0.85, ["--i" as string]: i }} />
                </div>
              ))}
            </div>
            <div className="flex gap-1.5 text-[10px] text-muted-foreground">
              {fc.forecast.map((f) => (
                <span key={f.date} className="flex-1 text-center">
                  {format(parseISO(f.date), "EEEEE")}
                </span>
              ))}
            </div>
            {fc.forecast.some((f) => f.alert) && <Badge variant="outline">Look-ahead alert this week</Badge>}
          </div>
        )}
      </CardContent>
    </GlowCard>
  )
}

export function MerchantDetailPage() {
  const { merchantId = "" } = useParams()
  const api = useApi()
  const { filters } = useFilters()
  const link = useFilterLink()
  const screen = useScreenLink()
  const navigate = useNavigate()
  const query = useQuery({
    queryKey: ["ops-merchant", merchantId, filters.start_date, filters.end_date],
    queryFn: ({ signal }) => api.merchantOps(merchantId, filters, signal),
    placeholderData: keepPreviousData,
    retry: (count, error) => (error as { kind?: string }).kind !== "not_found" && count < 2,
  })
  const d = query.data
  const pct = (v: number | null | undefined) => (v === null || v === undefined ? null : v * 100)
  const prev = d ? `previous ${d.daily.length} days` : undefined

  return (
    <>
      <Breadcrumb>
        <BreadcrumbList>
          <BreadcrumbItem>
            <BreadcrumbLink render={<Link to={screen("/")} />}>Overview</BreadcrumbLink>
          </BreadcrumbItem>
          <BreadcrumbSeparator />
          <BreadcrumbItem>
            <BreadcrumbLink render={<Link to={screen("/merchants")} />}>Merchants</BreadcrumbLink>
          </BreadcrumbItem>
          <BreadcrumbSeparator />
          <BreadcrumbItem>
            <BreadcrumbPage>{merchantId}</BreadcrumbPage>
          </BreadcrumbItem>
        </BreadcrumbList>
      </Breadcrumb>
      <PageHeader
        title={
          <span className="flex flex-wrap items-center gap-3">
            {d && <HealthRing value={d.health} status={d.status} size={44} />}
            {merchantId}
            {d?.category && <Badge variant="secondary">{d.category}</Badge>}
            {d && (
              <span className="text-sm font-medium" style={{ color: HEALTH_COLOR[d.status] }}>
                {d.status}
              </span>
            )}
          </span>
        }
        description={d ? `${fmtDate(d.context.filters.start_date)} – ${fmtDate(d.context.filters.end_date)} · health 100 = behaves exactly as usual` : "Merchant activity"}
        actions={
          <>
            <Button variant="outline" size="sm" nativeButton={false} render={<Link to={link("/transactions", { merchant_id: merchantId })} />}>
              <ArrowLeftRightIcon data-icon="inline-start" />
              Transactions
            </Button>
            <Button size="sm" nativeButton={false} render={<Link to={link(`/merchants/${encodeURIComponent(merchantId)}/brief`, { merchant_id: null })} />}>
              <DownloadIcon data-icon="inline-start" />
              Printable brief
            </Button>
          </>
        }
      >
        <FilterBar context={d?.context} hide={["merchant_id", "merchant_category", "payment_channel", "transaction_status", "source_split"]} />
      </PageHeader>

      {query.isError && !d ? (
        <ErrorState error={query.error} onRetry={() => query.refetch()} />
      ) : !d ? (
        <div className="flex flex-col gap-5">
          <Skeleton className="h-32 rounded-2xl" />
          <Skeleton className="h-96 rounded-2xl" />
        </div>
      ) : (
        <>
          <StaleBanner query={query} />
          <section className="grid grid-cols-2 gap-4 lg:grid-cols-4" aria-label="Merchant indicators">
            <KpiCard index={0} icon={ActivityIcon} label="Transactions" value={d.kpis.current.transactions} format={fmtInt} change={pct(d.kpis.change.transactions)} previous={prev} />
            <KpiCard index={1} icon={BanknoteIcon} label="Accepted value" value={d.kpis.current.accepted_value} format={(v) => `${fmtBigAmount(v)} DZD`} change={pct(d.kpis.change.accepted_value)} goodDirection="up" previous={prev} />
            <KpiCard index={2} icon={PercentIcon} label="Rejection rate" value={d.kpis.current.rejection_rate} format={(v) => fmtPercent(v)} change={pct(d.kpis.change.rejection_rate)} goodDirection="down" previous={prev} />
            <KpiCard index={3} icon={GridIcon} label="Unusual days" value={d.kpis.current.anomalous_days} format={fmtInt} change={pct(d.kpis.change.anomalous_days)} goodDirection="down" previous={prev} hint="Days flagged by the AI engine for this merchant." />
          </section>

          <GlowCard index={1}>
            <CardHeader>
              <CardTitle className="flex items-center gap-2">
                <ActivityIcon className="size-4 text-muted-foreground" />
                Activity against its own expected level
              </CardTitle>
              <CardDescription>
                Transactions per day vs what this merchant normally does on that weekday. Outside the grey band is unusual; red dots are days the AI engine flagged (click one to see why).
              </CardDescription>
            </CardHeader>
            <CardContent className="flex flex-col gap-3">
              <ExpectedLegend />
              <ExpectedChart
                points={d.daily.map((p) => ({ date: p.date, actual: p.actual, expected: p.expected, low: p.low, high: p.high, flagged: Boolean(p.flagged), holiday: p.holiday, note: p.signal }))}
                onPointClick={(p) => {
                  const day = d.daily.find((x) => x.date === p.date)
                  if (day?.episode) navigate(link(`/anomalies/${encodeURIComponent(day.episode)}`))
                }}
              />
            </CardContent>
          </GlowCard>

          <section className="grid grid-cols-1 gap-5 xl:grid-cols-8">
            <Episodes data={d} />
            <Outlook merchantId={merchantId} />
          </section>

          <HourDayMap data={d} />

          <MerchantProfilePanel merchantId={merchantId} />
        </>
      )}
    </>
  )
}
