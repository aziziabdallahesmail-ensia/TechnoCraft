import { keepPreviousData, useQuery } from "@tanstack/react-query"
import { ArrowLeftIcon } from "lucide-react"
import * as React from "react"
import { Link, useParams, useSearchParams } from "react-router"

import { PageHeader } from "@/components/app-shell"
import { BreakdownBars } from "@/components/charts"
import { PatternChart, ProfileIndicators } from "@/components/merchant-profile"
import {
  EmptyState,
  ErrorState,
  StaleBanner,
  TableSkeleton,
} from "@/components/states"
import { Pager } from "@/components/table-tools"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { useApi } from "@/lib/auth"
import { useUrlState } from "@/lib/filters"
import {
  fmtAmount,
  fmtDate,
  fmtDateTime,
  fmtInt,
  fmtPercent,
} from "@/lib/format"

export function ProfileClusterPage() {
  const { clusterId } = useParams()
  const [params] = useSearchParams()
  const runId = Number(params.get("run_id"))
  const id = Number(clusterId)
  const valid =
    Number.isSafeInteger(id) &&
    id > 0 &&
    Number.isSafeInteger(runId) &&
    runId > 0
  const api = useApi()
  const [q, setQ] = useUrlState<string>("q", "")
  const [pageText, setPage] = useUrlState<string>("page", "1")
  const page = Math.min(50_000, Math.max(1, Number(pageText) || 1))
  const [selected, setSelected] = React.useState<string[]>([])
  const query = useQuery({
    queryKey: ["profiling-cluster", id, runId, q, page],
    queryFn: ({ signal }) =>
      api.profilingCluster(
        id,
        runId,
        { q: q || undefined, limit: 20, offset: (page - 1) * 20 },
        signal
      ),
    enabled: valid,
    placeholderData: keepPreviousData,
  })
  const data = query.data
  if (!valid)
    return (
      <EmptyState
        title="Select a merchant group"
        description="Open a group from the profiling overview to view a saved snapshot."
        action={
          <Link className="underline" to="/profiling">
            View groups
          </Link>
        }
      />
    )
  return (
    <>
      <PageHeader
        title={data?.cluster.name ?? "Merchant group"}
        description={
          data
            ? `${fmtInt(data.cluster.member_count)} merchants · ${fmtDate(data.run.start_date)} – ${fmtDate(data.run.end_date)} · saved snapshot`
            : "Loading saved merchant patterns"
        }
        actions={
          <Button
            variant="outline"
            nativeButton={false}
            render={<Link to="/profiling" />}
          >
            <ArrowLeftIcon data-icon="inline-start" />
            Latest groups
          </Button>
        }
      />
      {query.isPending ? (
        <TableSkeleton rows={6} />
      ) : query.isError && !data ? (
        <ErrorState error={query.error} onRetry={() => query.refetch()} />
      ) : data ? (
        <>
          <StaleBanner query={query} />
          <p className="text-sm text-muted-foreground">
            Snapshot data as of {fmtDateTime(data.run.cutoff_at)}. This page
            stays on this grouping when new assignments are published. Merchant
            links open live profiles.
          </p>
          {data.run.latest_day_provisional && (
            <Badge className="self-start" variant="outline">
              Latest day was in progress at the snapshot cutoff
            </Badge>
          )}
          <ProfileIndicators metrics={data.cluster.metrics} />
          <Card>
            <CardHeader>
              <CardTitle>Daily activity pattern</CardTitle>
              <CardDescription>
                Normalized counts: zero is each merchant’s average; one is one
                standard deviation above it. The solid line is the DTW group
                prototype. Select up to five members below to compare their
                calendar-aligned patterns.
              </CardDescription>
            </CardHeader>
            <CardContent>
              <PatternChart
                centroid={data.cluster.centroid}
                startDate={data.run.start_date}
                overlays={data.items
                  .filter(({ profile }) =>
                    selected.includes(profile.merchant_id)
                  )
                  .map(({ profile }) => profile)}
              />
              <div
                className="mt-3 flex flex-wrap gap-2 text-xs"
                aria-live="polite"
              >
                <Badge variant="secondary">Solid: group prototype</Badge>
                {selected
                  .filter((merchant) =>
                    data.items.some(
                      ({ profile }) => profile.merchant_id === merchant
                    )
                  )
                  .map((merchant) => (
                    <Badge variant="outline" key={merchant}>
                      Dashed: {merchant}
                    </Badge>
                  ))}
              </div>
            </CardContent>
          </Card>
          <section
            className="grid gap-5 lg:grid-cols-2"
            aria-label="Group breakdowns"
          >
            <Card>
              <CardHeader>
                <CardTitle>Payment channels</CardTitle>
              </CardHeader>
              <CardContent>
                <BreakdownBars items={data.cluster.channel_breakdown} />
              </CardContent>
            </Card>
            <Card>
              <CardHeader>
                <CardTitle>Merchant categories</CardTitle>
              </CardHeader>
              <CardContent>
                <BreakdownBars items={data.cluster.category_breakdown} />
              </CardContent>
            </Card>
          </section>
          <Card>
            <CardHeader>
              <CardTitle>Group members</CardTitle>
              <CardDescription>
                Metrics and distances below belong to this saved snapshot. A
                smaller DTW distance means a closer match to the prototype.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-4">
              <Input
                aria-label="Search group members by merchant ID"
                placeholder="Search merchant ID…"
                value={q}
                onChange={(event) => {
                  setQ(event.target.value, { resetPage: true })
                  setSelected([])
                }}
              />
              {!data.items.length ? (
                <EmptyState compact title="No matching merchants" />
              ) : (
                <div
                  className="overflow-x-auto"
                  aria-busy={query.isPlaceholderData}
                >
                  <Table>
                    <TableHeader>
                      <TableRow>
                        <TableHead>Compare</TableHead>
                        <TableHead>Merchant</TableHead>
                        <TableHead className="text-right">
                          Transactions
                        </TableHead>
                        <TableHead className="text-right">Value</TableHead>
                        <TableHead className="text-right">
                          Rejection rate
                        </TableHead>
                        <TableHead className="text-right">
                          DTW distance
                        </TableHead>
                      </TableRow>
                    </TableHeader>
                    <TableBody>
                      {data.items.map(({ profile, distance }) => (
                        <TableRow key={profile.merchant_id}>
                          <TableCell>
                            <input
                              type="checkbox"
                              aria-label={`Compare ${profile.merchant_id}`}
                              checked={selected.includes(profile.merchant_id)}
                              disabled={
                                !selected.includes(profile.merchant_id) &&
                                selected.length >= 5
                              }
                              onChange={(event) =>
                                setSelected((current) =>
                                  event.target.checked
                                    ? [...current, profile.merchant_id]
                                    : current.filter(
                                        (m) => m !== profile.merchant_id
                                      )
                                )
                              }
                            />
                          </TableCell>
                          <TableCell>
                            <Link
                              className="font-medium underline underline-offset-4"
                              to={`/merchants/${encodeURIComponent(profile.merchant_id)}`}
                            >
                              {profile.merchant_id}
                            </Link>
                          </TableCell>
                          <TableCell className="text-right tabular-nums">
                            {fmtInt(profile.metrics.transaction_count)}
                          </TableCell>
                          <TableCell className="text-right tabular-nums">
                            {fmtAmount(profile.metrics.total_amount)}
                          </TableCell>
                          <TableCell className="text-right tabular-nums">
                            {fmtPercent(profile.metrics.declined_rate)}
                          </TableCell>
                          <TableCell className="text-right tabular-nums">
                            {distance.toFixed(2)}
                          </TableCell>
                        </TableRow>
                      ))}
                    </TableBody>
                  </Table>
                </div>
              )}
              <Pager
                total={data.total}
                page={page}
                pageSize={20}
                onPage={(p) => {
                  setPage(String(p))
                  setSelected([])
                }}
              />
            </CardContent>
          </Card>
        </>
      ) : null}
    </>
  )
}
