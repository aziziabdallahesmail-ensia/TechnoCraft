import { useQuery } from "@tanstack/react-query"
import { ArrowRightIcon, CheckCircle2Icon, DownloadIcon, ListChecksIcon, StoreIcon } from "lucide-react"
import { Link, useParams } from "react-router"

import { PageHeader } from "@/components/app-shell"
import { AnomalyTypeBadge, CriticalityBadge } from "@/components/badges"
import { Delta } from "@/components/kpi"
import { Meter, StatTile } from "@/components/motion"
import { ErrorState } from "@/components/states"
import { Badge } from "@/components/ui/badge"
import { Breadcrumb, BreadcrumbItem, BreadcrumbLink, BreadcrumbList, BreadcrumbPage, BreadcrumbSeparator } from "@/components/ui/breadcrumb"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Skeleton } from "@/components/ui/skeleton"
import { useApi } from "@/lib/auth"
import { useFilterLink } from "@/lib/filters"
import { displayKey, fmtAmount, fmtDate, fmtInt, fmtPercent } from "@/lib/format"
import type { MerchantBrief } from "@/lib/types"

const RATING_COLOR: Record<MerchantBrief["rating"], string> = {
  Stable: "var(--status-good)",
  "Under watch": "var(--status-warning)",
  "Action needed": "var(--status-critical)",
}

const pct = (ratio: number | null | undefined) => (ratio == null ? null : ratio * 100)

export function MerchantBriefPage() {
  const { merchantId = "" } = useParams()
  const api = useApi()
  const link = useFilterLink()
  const query = useQuery({
    queryKey: ["merchant-brief", merchantId],
    queryFn: ({ signal }) => api.merchantBrief(merchantId, signal),
    retry: false,
    refetchInterval: false,
  })
  const b = query.data
  const merchantLink = link(`/merchants/${encodeURIComponent(merchantId)}`, { merchant_id: null })
  return (
    <>
      <Breadcrumb className="print:hidden">
        <BreadcrumbList>
          <BreadcrumbItem>
            <BreadcrumbLink render={<Link to={link("/merchants", { merchant_id: null })} />}>Merchants</BreadcrumbLink>
          </BreadcrumbItem>
          <BreadcrumbSeparator />
          <BreadcrumbItem>
            <BreadcrumbLink render={<Link to={merchantLink} />}>{merchantId}</BreadcrumbLink>
          </BreadcrumbItem>
          <BreadcrumbSeparator />
          <BreadcrumbItem>
            <BreadcrumbPage>Brief</BreadcrumbPage>
          </BreadcrumbItem>
        </BreadcrumbList>
      </Breadcrumb>
      <PageHeader
        title={`Merchant brief · ${merchantId}`}
        description={b ? `${displayKey(b.category)} · ${fmtDate(b.start)} – ${fmtDate(b.end)} (last 28 days) · computed from the AI engine's results, no card data` : "One-page operational brief"}
        actions={
          <span className="flex gap-2 print:hidden">
            <Button variant="outline" size="sm" nativeButton={false} render={<Link to={merchantLink} />}>
              <StoreIcon data-icon="inline-start" />
              Merchant
            </Button>
            <Button size="sm" onClick={() => window.print()}>
              <DownloadIcon data-icon="inline-start" />
              Print / save PDF
            </Button>
          </span>
        }
      />
      {query.isPending ? (
        <Skeleton className="h-96 w-full" />
      ) : query.isError ? (
        <ErrorState error={query.error} onRetry={() => query.refetch()} />
      ) : (
        b && (
          <>
            <Card className="border-l-4" style={{ borderLeftColor: RATING_COLOR[b.rating] }}>
              <CardContent className="flex flex-wrap items-center justify-between gap-4">
                <div className="flex flex-col gap-1">
                  <span className="text-[0.7rem] font-semibold tracking-[0.08em] text-muted-foreground uppercase">Overall status</span>
                  <span className="text-2xl font-bold" style={{ color: RATING_COLOR[b.rating] }}>
                    {b.rating}
                  </span>
                </div>
                <div className="flex min-w-56 flex-1 flex-col gap-1.5 sm:max-w-sm">
                  <div className="flex justify-between text-sm">
                    <span>Health score</span>
                    <span className="font-mono tabular-nums">
                      {b.health == null ? "—" : `${b.health.toFixed(0)}/100`}
                      {b.health_start != null && b.health != null && <span className="text-muted-foreground"> (from {b.health_start.toFixed(0)})</span>}
                    </span>
                  </div>
                  <Meter value={(b.health ?? 0) / 100} color={RATING_COLOR[b.rating]} />
                </div>
              </CardContent>
            </Card>
            <section className="grid grid-cols-2 gap-3 lg:grid-cols-5">
              <StatTile label="Payment attempts" value={fmtInt(b.current.transactions)} sub={<Delta change={pct(b.delta.transactions)} goodDirection="up" />} />
              <StatTile label="Accepted" value={fmtInt(b.current.accepted)} sub={<Delta change={pct(b.delta.accepted)} goodDirection="up" />} />
              <StatTile label="Accepted value" value={`${fmtAmount(b.current.value)} DZD`} sub={<Delta change={pct(b.delta.value)} goodDirection="up" />} />
              <StatTile label="Average ticket" value={`${fmtAmount(b.current.avg_ticket)} DZD`} sub={<Delta change={pct(b.delta.avg_ticket)} />} />
              <StatTile
                label="Rejection rate"
                value={fmtPercent(b.current.rejection_rate)}
                sub={b.previous ? `previous period ${fmtPercent(b.previous.rejection_rate)}` : undefined}
              />
            </section>
            <Card>
              <CardHeader>
                <CardTitle>Operational episodes</CardTitle>
                <CardDescription>Anomalies detected by the AI engine in the period, with their grounded explanation</CardDescription>
              </CardHeader>
              <CardContent className="flex flex-col gap-4">
                {b.episodes.length === 0 ? (
                  <p className="flex items-center gap-2 text-sm text-muted-foreground">
                    <CheckCircle2Icon className="size-4" style={{ color: "var(--status-good)" }} />
                    No operational anomaly detected during the period.
                  </p>
                ) : (
                  b.episodes.map((e) => (
                    <div key={e.anomaly_id} className="flex flex-col gap-2 rounded-lg border p-3">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-medium">
                          {fmtDate(e.start)}
                          {e.end !== e.start ? ` – ${fmtDate(e.end)}` : ""}
                        </span>
                        <CriticalityBadge value={e.criticality} />
                        <AnomalyTypeBadge value={e.official_type} />
                        {e.network_incident && <Badge variant="outline">Network incident (not merchant-specific)</Badge>}
                        <span className="ml-auto font-mono text-sm text-muted-foreground tabular-nums">impact ≈ {fmtAmount(e.impact_dzd)} DZD</span>
                      </div>
                      {e.summary && <p className="text-sm leading-relaxed">{e.summary}</p>}
                      <Button className="w-fit print:hidden" variant="secondary" size="xs" nativeButton={false} render={<Link to={link(`/anomalies/${encodeURIComponent(e.anomaly_id)}`)} />}>
                        Full explanation
                        <ArrowRightIcon data-icon="inline-end" />
                      </Button>
                    </div>
                  ))
                )}
              </CardContent>
            </Card>
            <section className="grid grid-cols-1 gap-4 lg:grid-cols-2">
              <Card>
                <CardHeader>
                  <CardTitle>7-day outlook</CardTitle>
                  <CardDescription>From the forecasting model</CardDescription>
                </CardHeader>
                <CardContent className="text-sm">
                  {b.outlook ? (
                    <div className="flex flex-col gap-2">
                      <p>
                        Expected <span className="font-mono font-semibold">{fmtInt(b.outlook.p50)}</span> transactions between {fmtDate(b.outlook.start)} and{" "}
                        {fmtDate(b.outlook.end)} (80% range {fmtInt(b.outlook.p10)}–{fmtInt(b.outlook.p90)}).
                      </p>
                      {b.outlook.alerts.length > 0 && <p>Look-ahead alerts: {b.outlook.alerts.map((a) => `${fmtDate(a.date)} ${a.alert.replaceAll("_", " ").toLowerCase()}`).join(", ")}.</p>}
                    </div>
                  ) : (
                    <p className="text-muted-foreground">No forecast has been produced yet (see the Forecast screen).</p>
                  )}
                </CardContent>
              </Card>
              <Card>
                <CardHeader>
                  <CardTitle className="flex items-center gap-2">
                    <ListChecksIcon className="size-4" />
                    Recommended follow-up
                  </CardTitle>
                </CardHeader>
                <CardContent>
                  <ul className="flex list-disc flex-col gap-1.5 pl-5 text-sm">
                    {b.follow_up.map((f) => (
                      <li key={f}>{f}</li>
                    ))}
                  </ul>
                </CardContent>
              </Card>
            </section>
          </>
        )
      )}
    </>
  )
}
