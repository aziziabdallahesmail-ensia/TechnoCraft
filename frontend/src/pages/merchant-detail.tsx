import { keepPreviousData, useQuery } from "@tanstack/react-query"
import { format, parseISO } from "date-fns"
import { ArrowLeftRightIcon, BanknoteIcon, CalculatorIcon, CalendarIcon, ChevronRightIcon, DownloadIcon, PercentIcon, XCircleIcon } from "lucide-react"
import * as React from "react"
import { Link, useParams } from "react-router"

import { AnomalyAttention } from "@/components/anomaly-attention"
import { PageHeader } from "@/components/app-shell"
import { QualityFlags, StatusBadge } from "@/components/badges"
import { BreakdownBars, StatusShare } from "@/components/charts"
import { FilterBar } from "@/components/filter-bar"
import { KpiCard, KpiSkeleton } from "@/components/kpi"
import { MerchantProfilePanel } from "@/components/merchant-profile"
import { EmptyState, ErrorState, StaleBanner, TableSkeleton } from "@/components/states"
import { rowProps } from "@/components/table-tools"
import { TransactionSheet } from "@/components/transaction-sheet"
import { Badge } from "@/components/ui/badge"
import { Breadcrumb, BreadcrumbItem, BreadcrumbLink, BreadcrumbList, BreadcrumbPage, BreadcrumbSeparator } from "@/components/ui/breadcrumb"
import { Button } from "@/components/ui/button"
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { useApi } from "@/lib/auth"
import { useFilterLink, useFilters, useScreenLink } from "@/lib/filters"
import { displayKey, fmtAmount, fmtBigAmount, fmtDate, fmtDateTime, fmtInt, fmtPercent, toNumber } from "@/lib/format"
import { TrendCard } from "@/pages/dashboard"

export function MerchantDetailPage() {
  const { merchantId = "" } = useParams()
  const api = useApi()
  const { filters } = useFilters()
  const link = useFilterLink()
  const screen = useScreenLink()
  const [selected, setSelected] = React.useState<number | null>(null)
  const scoped = { ...filters, merchant_id: merchantId }

  const detail = useQuery({
    queryKey: ["merchant", merchantId, filters],
    queryFn: ({ signal }) => api.merchant(merchantId, filters, signal),
    placeholderData: keepPreviousData,
    retry: (count, error) => (error as { kind?: string }).kind !== "not_found" && count < 2,
  })
  const recent = useQuery({
    queryKey: ["transactions", scoped, "timestamp", "desc", 1, 10],
    queryFn: ({ signal }) => api.transactions(scoped, { sort_by: "timestamp", order: "desc", limit: 10 }, signal),
    placeholderData: keepPreviousData,
  })

  const d = detail.data
  const s = d?.summary
  const previous = s?.previous_period.start_date
    ? `${format(parseISO(s.previous_period.start_date), "d MMM")} – ${format(parseISO(s.previous_period.end_date as string), "d MMM")}`
    : undefined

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
          <span className="flex flex-wrap items-center gap-2">
            {merchantId}
            {d?.merchant.merchant_categories.map((c) => (
              <Badge key={c} variant="secondary">
                {displayKey(c)}
              </Badge>
            ))}
          </span>
        }
        description={
          s
            ? `${fmtDate(s.context.filters.start_date)} – ${fmtDate(s.context.filters.end_date)} · last transaction ${fmtDateTime(d?.merchant.last_transaction_at)}`
            : "Merchant activity"
        }
        actions={
          <>
            <Button variant="outline" size="sm" nativeButton={false} render={<Link to={link("/transactions", { merchant_id: merchantId })} />}>
              <ArrowLeftRightIcon data-icon="inline-start" />
              All transactions
            </Button>
            <Button variant="outline" size="sm" nativeButton={false} render={<Link to={`/forecast?merchant=${encodeURIComponent(merchantId)}`} />}>
              <CalendarIcon data-icon="inline-start" />
              Forecast
            </Button>
            <Button size="sm" nativeButton={false} render={<Link to={link(`/merchants/${encodeURIComponent(merchantId)}/brief`, { merchant_id: null })} />}>
              <DownloadIcon data-icon="inline-start" />
              Brief
            </Button>
          </>
        }
      >
        <FilterBar context={s?.context} hide={["merchant_id"]} />
      </PageHeader>

      {detail.isError && !d ? (
        <ErrorState error={detail.error} onRetry={() => detail.refetch()} />
      ) : (
        <>
          <StaleBanner query={detail} />
          <AnomalyAttention merchantId={merchantId} />
          <section className="grid grid-cols-1 gap-5 sm:grid-cols-2 xl:grid-cols-5" aria-label="Merchant indicators">
            {!s ? (
              <KpiSkeleton />
            ) : (
              <>
                <KpiCard label="Transactions" icon={ArrowLeftRightIcon} value={s.current.transaction_count} format={fmtInt} index={0} change={s.change_percent.transaction_count} previous={previous} goodDirection="up" />
                <KpiCard label="Total value" icon={BanknoteIcon} value={toNumber(s.current.total_amount)} format={fmtBigAmount} fullValue={fmtAmount(s.current.total_amount)} index={1} change={s.change_percent.total_amount} previous={previous} goodDirection="up" />
                <KpiCard label="Average amount" icon={CalculatorIcon} value={toNumber(s.current.average_amount)} format={fmtAmount} index={2} change={s.change_percent.average_amount} previous={previous} />
                <KpiCard label="Rejected" icon={XCircleIcon} value={s.current.declined_count} format={fmtInt} index={3} change={s.change_percent.declined_count} previous={previous} goodDirection="down" />
                <KpiCard label="Rejection rate" icon={PercentIcon} value={s.current.declined_rate} format={(v) => fmtPercent(v)} index={4} change={s.change_percent.declined_rate} previous={previous} goodDirection="down" />
              </>
            )}
          </section>

          <TrendCard title="Merchant activity over time" merchantId={merchantId} />

          <MerchantProfilePanel merchantId={merchantId} />

          <section className="grid grid-cols-1 gap-5 lg:grid-cols-2">
            <Card>
              <CardHeader>
                <CardTitle>By payment channel</CardTitle>
                <CardDescription>Transactions per channel for this merchant</CardDescription>
              </CardHeader>
              <CardContent>
                {!d ? <TableSkeleton rows={3} columns={2} /> : d.channel_breakdown.length ? <BreakdownBars items={d.channel_breakdown} /> : <EmptyState compact title="No activity in this period" />}
              </CardContent>
            </Card>
            <Card>
              <CardHeader>
                <CardTitle>Transaction outcomes</CardTitle>
                <CardDescription>Accepted vs rejected</CardDescription>
              </CardHeader>
              <CardContent>
                {!d ? <TableSkeleton rows={3} columns={2} /> : d.status_breakdown.length ? <StatusShare items={d.status_breakdown} /> : <EmptyState compact title="No activity in this period" />}
              </CardContent>
            </Card>
          </section>

          <Card>
            <CardHeader>
              <CardTitle>Latest transactions</CardTitle>
              <CardDescription>Most recent records in the selected period. Click one for details.</CardDescription>
              <CardAction>
                <Button variant="ghost" size="sm" nativeButton={false} render={<Link to={link("/transactions", { merchant_id: merchantId })} />}>
                  View all
                  <ChevronRightIcon data-icon="inline-end" />
                </Button>
              </CardAction>
            </CardHeader>
            <CardContent className="px-0">
              {recent.isPending ? (
                <div className="px-4">
                  <TableSkeleton rows={5} />
                </div>
              ) : recent.isError && !recent.data ? (
                <ErrorState compact error={recent.error} onRetry={() => recent.refetch()} />
              ) : !recent.data?.items.length ? (
                <EmptyState compact title="No transactions in this period" />
              ) : (
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead className="pl-4">ID</TableHead>
                      <TableHead>Time</TableHead>
                      <TableHead className="text-right">Amount</TableHead>
                      <TableHead>Status</TableHead>
                      <TableHead className="hidden md:table-cell">Channel</TableHead>
                      <TableHead className="pr-4">Quality</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {recent.data.items.map((t) => (
                      <TableRow key={t.transaction_id} {...rowProps(() => setSelected(t.transaction_id))}>
                        <TableCell className="pl-4 font-mono text-xs">#{t.transaction_id}</TableCell>
                        <TableCell>{fmtDateTime(t.timestamp)}</TableCell>
                        <TableCell className="text-right font-mono tabular-nums">{fmtAmount(t.amount)}</TableCell>
                        <TableCell>
                          <StatusBadge status={t.transaction_status} />
                        </TableCell>
                        <TableCell className="hidden md:table-cell">{displayKey(t.payment_channel)}</TableCell>
                        <TableCell className="pr-4">
                          <QualityFlags flags={t.quality_flags} compact />
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              )}
            </CardContent>
          </Card>
        </>
      )}
      <TransactionSheet id={selected} onClose={() => setSelected(null)} />
    </>
  )
}
