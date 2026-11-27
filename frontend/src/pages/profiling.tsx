import { useQuery } from "@tanstack/react-query"
import { ArrowRightIcon, UsersRoundIcon } from "lucide-react"
import { Link } from "react-router"

import { PageHeader } from "@/components/app-shell"
import { PatternChart } from "@/components/merchant-profile"
import {
  EmptyState,
  ErrorState,
  StaleBanner,
  TableSkeleton,
} from "@/components/states"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import { useApi } from "@/lib/auth"
import {
  fmtAmount,
  fmtDate,
  fmtDateTime,
  fmtInt,
  fmtPercent,
  humanize,
} from "@/lib/format"

const STATE_LABEL = {
  warming_up: "Preparing groups",
  current: "Up to date",
  catching_up: "Update pending",
  stale: "Refresh delayed",
  insufficient_data: "More activity patterns needed",
}

export function ProfilingPage() {
  const api = useApi()
  const query = useQuery({
    queryKey: ["profiling-clusters"],
    queryFn: ({ signal }) => api.profilingClusters(signal),
  })
  const data = query.data
  const run = data?.run
  const cadence = data
    ? data.refresh_interval_seconds % 60 === 0
      ? `${data.refresh_interval_seconds / 60} ${data.refresh_interval_seconds === 60 ? "minute" : "minutes"}`
      : `${data.refresh_interval_seconds} seconds`
    : "five minutes"
  return (
    <>
      <PageHeader
        title="Merchant profiling"
        description="Discover merchants with similar daily activity patterns, regardless of their size."
      />
      {query.isPending ? (
        <TableSkeleton rows={6} />
      ) : query.isError && !data ? (
        <ErrorState error={query.error} onRetry={() => query.refetch()} />
      ) : data ? (
        <>
          <StaleBanner query={query} />
          <Card>
            <CardContent className="space-y-3 pt-5">
              <div className="flex flex-wrap items-center gap-2">
                <Badge
                  variant={data.state === "stale" ? "destructive" : "secondary"}
                >
                  {STATE_LABEL[data.state]}
                </Badge>
                <span className="text-sm">
                  All merchants · latest 30 days · daily transaction patterns
                </span>
                {run?.latest_day_provisional && (
                  <Badge variant="outline">Latest day in progress</Badge>
                )}
              </div>
              <p className="text-sm text-muted-foreground">
                Groups refresh every {cadence} when activity changes. Pattern
                charts are normalized; a value of zero means a merchant’s
                average daily activity.
              </p>
              {run && (
                <p className="text-xs text-muted-foreground">
                  {fmtDate(run.start_date)} – {fmtDate(run.end_date)} · data as
                  of {fmtDateTime(run.cutoff_at)} · {fmtInt(run.merchant_count)}{" "}
                  merchants
                  {run.silhouette_score !== null &&
                    ` · separation score ${run.silhouette_score.toFixed(2)} (higher is better)`}
                </p>
              )}
            </CardContent>
          </Card>
          {(data.state === "stale" || data.state === "catching_up") && (
            <Alert>
              <AlertTitle>
                {data.state === "stale"
                  ? "Showing the last saved grouping"
                  : "New activity is being processed"}
              </AlertTitle>
              <AlertDescription>
                Live merchant profiles continue to use processed transactions.
                Group assignments will update after the next successful refresh.
              </AlertDescription>
            </Alert>
          )}
          {!data.clusters.length ? (
            <EmptyState
              icon={UsersRoundIcon}
              title={
                run
                  ? "Not enough distinct patterns to form groups"
                  : "Preparing the first merchant groups"
              }
              description="Grouping needs at least four merchants with 30 days of history and varying daily counts. Each group needs at least two members. Live merchant profiles remain available."
              action={
                <Button
                  variant="outline"
                  nativeButton={false}
                  render={<Link to="/merchants" />}
                >
                  Browse merchants
                </Button>
              }
            />
          ) : (
            <section
              className="grid gap-5 md:grid-cols-2 xl:grid-cols-3"
              aria-label="Merchant groups"
            >
              {data.clusters.map((cluster) => (
                <Card
                  key={`${run!.id}-${cluster.cluster_id}`}
                  className="transition-colors hover:border-primary/50"
                >
                  <CardHeader>
                    <CardTitle>{cluster.name}</CardTitle>
                    <CardDescription>
                      {fmtInt(cluster.member_count)} merchants with similar
                      activity patterns
                    </CardDescription>
                  </CardHeader>
                  <CardContent className="space-y-4">
                    <PatternChart
                      compact
                      centroid={cluster.centroid}
                      startDate={run!.start_date}
                    />
                    <dl className="grid grid-cols-2 gap-3 text-sm">
                      <div>
                        <dt className="text-muted-foreground">Transactions</dt>
                        <dd className="font-semibold tabular-nums">
                          {fmtInt(cluster.metrics.transaction_count)}
                        </dd>
                      </div>
                      <div>
                        <dt className="text-muted-foreground">Total value</dt>
                        <dd className="font-semibold tabular-nums">
                          {fmtAmount(cluster.metrics.total_amount)}
                        </dd>
                      </div>
                      <div>
                        <dt className="text-muted-foreground">
                          Rejection rate
                        </dt>
                        <dd className="font-semibold tabular-nums">
                          {fmtPercent(cluster.metrics.declined_rate)}
                        </dd>
                      </div>
                      <div>
                        <dt className="text-muted-foreground">
                          Representative
                        </dt>
                        <dd className="font-medium">
                          {cluster.representative_merchant_id}
                        </dd>
                      </div>
                    </dl>
                    <Button
                      className="w-full"
                      variant="outline"
                      nativeButton={false}
                      render={
                        <Link
                          to={`/profiling/clusters/${cluster.cluster_id}?run_id=${run!.id}`}
                        />
                      }
                    >
                      Explore {cluster.name.toLowerCase()}
                      <ArrowRightIcon data-icon="inline-end" />
                    </Button>
                  </CardContent>
                </Card>
              ))}
            </section>
          )}
          {Object.keys(data.unclustered_counts).length > 0 && (
            <Card>
              <CardHeader>
                <CardTitle>Merchants outside the current groups</CardTitle>
                <CardDescription>
                  Their live profiles remain available in the merchant
                  directory.
                </CardDescription>
              </CardHeader>
              <CardContent className="flex flex-wrap gap-2">
                {Object.entries(data.unclustered_counts).map(
                  ([reason, count]) => (
                    <Badge variant="outline" key={reason}>
                      {humanize(reason)}: {count}
                    </Badge>
                  )
                )}
                <Link
                  className="text-sm underline underline-offset-4"
                  to="/merchants"
                >
                  Browse merchants
                </Link>
              </CardContent>
            </Card>
          )}
        </>
      ) : null}
    </>
  )
}
