import { useQuery } from "@tanstack/react-query"
import { useState } from "react"
import { addDays, format, parseISO } from "date-fns"
import {
  ArrowLeftRightIcon,
  CpuIcon,
  LightbulbIcon,
  ListChecksIcon,
  StoreIcon,
} from "lucide-react"
import { Link, useParams } from "react-router"

import { PageHeader } from "@/components/app-shell"
import { DetectionFreshness } from "@/components/detection-freshness"
import {
  AnomalyTypeBadge,
  CriticalityBadge,
  ScoreMeter,
} from "@/components/badges"
import { TrendChart, type TrendMetric } from "@/components/charts"
import { ErrorState } from "@/components/states"
import {
  Breadcrumb,
  BreadcrumbItem,
  BreadcrumbLink,
  BreadcrumbList,
  BreadcrumbPage,
  BreadcrumbSeparator,
} from "@/components/ui/breadcrumb"
import { EngineExplainability } from "@/components/xai"
import { Button } from "@/components/ui/button"
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import {
  Empty,
  EmptyContent,
  EmptyDescription,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
} from "@/components/ui/empty"
import { Skeleton } from "@/components/ui/skeleton"
import { ApiError } from "@/lib/api"
import { useApi } from "@/lib/auth"
import { useFilterLink, useScreenLink } from "@/lib/filters"
import { fmtAmount, fmtChange, fmtDate, humanize, toNumber } from "@/lib/format"

/** Which trend measure best illustrates an indicator name returned by the explainer. */
function metricFor(indicator: string): TrendMetric {
  const name = indicator.toLowerCase()
  if (name.includes("declin") || name.includes("reject")) return "declined_rate"
  if (name.includes("average")) return "average_amount"
  if (name.includes("amount") || name.includes("value")) return "total_amount"
  return "transaction_count"
}

function ObservedVsReference({
  observed,
  reference,
  indicator,
}: {
  observed: string
  reference: string
  indicator: string
}) {
  const o = toNumber(observed) ?? 0
  const r = toNumber(reference) ?? 0
  const max = Math.max(Math.abs(o), Math.abs(r), 1e-9)
  const change = r !== 0 ? ((o - r) / Math.abs(r)) * 100 : null
  const rows = [
    {
      label: "Observed",
      value: o,
      text: fmtAmount(observed),
      color: "var(--status-critical)",
    },
    {
      label: "Usual level",
      value: r,
      text: fmtAmount(reference),
      color: "var(--chart-1)",
    },
  ]
  return (
    <div className="flex flex-col gap-3">
      <p className="text-sm text-muted-foreground">{humanize(indicator)}</p>
      {rows.map((row) => (
        <div
          key={row.label}
          className="grid grid-cols-[6.5rem_1fr_auto] items-center gap-3"
        >
          <span className="text-sm">{row.label}</span>
          <div className="h-3 overflow-hidden rounded-full bg-muted">
            <div
              className="h-full rounded-full"
              style={{
                width: `${(Math.abs(row.value) / max) * 100}%`,
                background: row.color,
              }}
            />
          </div>
          <span className="font-mono text-sm tabular-nums">{row.text}</span>
        </div>
      ))}
      <p className="text-sm">
        Difference:{" "}
        <span className="font-mono font-semibold">{fmtChange(change)}</span>{" "}
        compared with the merchant's historical reference.
      </p>
    </div>
  )
}

export function AnomalyDetailPage() {
  const { anomalyId = "" } = useParams()
  const api = useApi()
  const link = useFilterLink()
  const screen = useScreenLink()
  const anomaly = useQuery({
    queryKey: ["anomaly", anomalyId],
    queryFn: ({ signal }) => api.anomaly(anomalyId, signal),
    retry: false,
    refetchInterval: false,
  })
  const explanation = useQuery({
    queryKey: ["anomaly-explanation", anomalyId],
    queryFn: ({ signal }) => api.explanation(anomalyId, signal),
    enabled: anomaly.isSuccess,
    retry: false,
    refetchInterval: false,
  })
  const xai = useQuery({
    queryKey: ["anomaly-xai", anomalyId],
    queryFn: ({ signal }) =>
      api.anomalyXai(
        anomalyId,
        anomaly.data
          ? {
              merchant_id: anomaly.data.merchant_id,
              start: anomaly.data.period.start_date,
              end: anomaly.data.period.end_date,
            }
          : null,
        signal
      ),
    enabled: anomaly.isSuccess,
    retry: false,
    refetchInterval: false,
  })
  const [xaiDay, setXaiDay] = useState<string | null>(null)
  const a = anomaly.data
  const e = explanation.data
  // Context window: two weeks either side of the anomalous period.
  const window =
    a?.period.start_date && a.period.end_date
      ? {
          merchant_id: a.merchant_id,
          start_date: format(
            addDays(parseISO(a.period.start_date), -14),
            "yyyy-MM-dd"
          ),
          end_date: format(
            addDays(parseISO(a.period.end_date), 7),
            "yyyy-MM-dd"
          ),
        }
      : null
  const trend = useQuery({
    queryKey: ["trends", window, "daily"],
    queryFn: ({ signal }) => api.trends(window!, "daily", signal),
    enabled: Boolean(window),
  })

  const crumbs = (
    <Breadcrumb>
      <BreadcrumbList>
        <BreadcrumbItem>
          <BreadcrumbLink render={<Link to={screen("/anomalies")} />}>
            Anomalies
          </BreadcrumbLink>
        </BreadcrumbItem>
        <BreadcrumbSeparator />
        <BreadcrumbItem>
          <BreadcrumbPage>
            {a
              ? `${a.merchant_id} · ${fmtDate(a.period.start_date)}`
              : anomalyId}
          </BreadcrumbPage>
        </BreadcrumbItem>
      </BreadcrumbList>
    </Breadcrumb>
  )

  if (anomaly.isPending) {
    return (
      <>
        {crumbs}
        <Skeleton className="h-10 w-72" />
        <Skeleton className="h-64 w-full" />
      </>
    )
  }

  if (anomaly.isError) {
    const unavailable =
      anomaly.error instanceof ApiError &&
      anomaly.error.code === "detection_unavailable"
    return (
      <>
        {crumbs}
        {unavailable ? (
          <Empty className="border border-dashed" role="status">
            <EmptyHeader>
              <EmptyMedia variant="icon">
                <CpuIcon />
              </EmptyMedia>
              <EmptyTitle>Explanation unavailable</EmptyTitle>
              <EmptyDescription>
                The anomaly detection engine is not connected yet, so there is
                no detection or explanation to show. This page will display the
                observed value versus the usual level, the main contributing
                factors, a plain-language explanation and the supporting
                transactions once it is.
              </EmptyDescription>
            </EmptyHeader>
            <EmptyContent>
              <Button
                variant="outline"
                size="sm"
                nativeButton={false}
                render={<Link to={screen("/anomalies")} />}
              >
                Back to anomalies
              </Button>
            </EmptyContent>
          </Empty>
        ) : (
          <ErrorState error={anomaly.error} onRetry={() => anomaly.refetch()} />
        )}
      </>
    )
  }

  const supporting = a
    ? link("/transactions", {
        merchant_id: a.merchant_id,
        start_date: a.period.start_date,
        end_date: a.period.end_date ?? a.period.start_date,
      })
    : "#"

  return (
    <>
      {crumbs}
      <PageHeader
        title={
          <span className="flex flex-wrap items-center gap-2">
            {a!.merchant_id}
            <CriticalityBadge value={a!.criticality} />
            <AnomalyTypeBadge value={a!.anomaly_type} />
          </span>
        }
        description={`${fmtDate(a!.period.start_date)}${a!.period.end_date && a!.period.end_date !== a!.period.start_date ? ` – ${fmtDate(a!.period.end_date)}` : ""}`}
        actions={
          <>
            <ScoreMeter score={a!.score} />
            <Button
              variant="outline"
              size="sm"
              nativeButton={false}
              render={
                <Link
                  to={link(`/merchants/${encodeURIComponent(a!.merchant_id)}`, {
                    merchant_id: null,
                  })}
                />
              }
            >
              <StoreIcon data-icon="inline-start" />
              Merchant
            </Button>
            <Button
              size="sm"
              nativeButton={false}
              render={<Link to={supporting} />}
            >
              <ArrowLeftRightIcon data-icon="inline-start" />
              Supporting transactions
            </Button>
          </>
        }
      />

      <DetectionFreshness />
      {a?.run_id && (
        <p className="mb-4 text-xs text-muted-foreground">
          Episode run {a.run_id.slice(0, 8)} · Evaluated through{" "}
          {a.cutoff ? fmtDate(a.cutoff) : "—"}
        </p>
      )}
      {explanation.isPending ? (
        <Skeleton className="h-48 w-full" />
      ) : explanation.isError ? (
        <ErrorState
          error={explanation.error}
          onRetry={() => explanation.refetch()}
        />
      ) : (
        e && (
          <>
            <Card
              className="border-l-4"
              style={{ borderLeftColor: "var(--status-serious)" }}
            >
              <CardHeader>
                <CardTitle className="flex items-center gap-2">
                  <LightbulbIcon className="size-4" />
                  What happened
                </CardTitle>
              </CardHeader>
              <CardContent>
                <p className="text-base leading-relaxed">{e.explanation}</p>
              </CardContent>
            </Card>
            <section className="grid grid-cols-1 gap-4 lg:grid-cols-2">
              <Card>
                <CardHeader>
                  <CardTitle>Observed vs usual level</CardTitle>
                  <CardDescription>
                    Reference computed from this merchant's own history
                  </CardDescription>
                </CardHeader>
                <CardContent>
                  <ObservedVsReference
                    observed={e.observed_value}
                    reference={e.reference_value}
                    indicator={e.affected_indicator}
                  />
                </CardContent>
              </Card>
              <Card>
                <CardHeader>
                  <CardTitle className="flex items-center gap-2">
                    <ListChecksIcon className="size-4" />
                    Main contributing factors
                  </CardTitle>
                  <CardDescription>Ordered by contribution</CardDescription>
                </CardHeader>
                <CardContent>
                  {e.contributing_factors.length ? (
                    <ol className="flex list-decimal flex-col gap-2 pl-5 text-sm">
                      {e.contributing_factors.map((factor) => (
                        <li key={factor}>{factor}</li>
                      ))}
                    </ol>
                  ) : (
                    <p className="text-sm text-muted-foreground">
                      No single dominant factor.
                    </p>
                  )}
                </CardContent>
              </Card>
            </section>
            <Card>
              <CardHeader>
                <CardTitle>Merchant activity around the event</CardTitle>
                <CardDescription>
                  Two weeks before to one week after; anomalous days are marked
                </CardDescription>
              </CardHeader>
              <CardContent>
                {trend.isPending ? (
                  <Skeleton className="h-64 w-full" />
                ) : trend.isError ? (
                  <ErrorState
                    compact
                    error={trend.error}
                    onRetry={() => trend.refetch()}
                  />
                ) : (
                  trend.data && (
                    <TrendChart
                      items={trend.data.items}
                      metric={metricFor(e.affected_indicator)}
                      granularity="daily"
                      highlight={{
                        start: a!.period.start_date ?? "",
                        end: a!.period.end_date ?? a!.period.start_date ?? "",
                      }}
                    />
                  )
                )}
              </CardContent>
            </Card>
            {xai.isPending ? (
              <Skeleton className="h-64 w-full" />
            ) : xai.isError ? (
              <ErrorState compact error={xai.error} onRetry={() => xai.refetch()} />
            ) : (
              xai.data && <EngineExplainability data={xai.data} day={xaiDay ?? xai.data.peak_date} onDayChange={setXaiDay} />
            )}
          </>
        )
      )}
    </>
  )
}
