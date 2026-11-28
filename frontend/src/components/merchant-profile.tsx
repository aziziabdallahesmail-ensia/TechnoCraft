import { useQuery } from "@tanstack/react-query"
import { addDays, format, parseISO } from "date-fns"
import { Link } from "react-router"
import { CartesianGrid, Line, LineChart, XAxis, YAxis } from "recharts"

import { TrendChart } from "@/components/charts"
import { prefersReducedMotion } from "@/components/motion"
import {
  EmptyState,
  ErrorState,
  StaleBanner,
  TableSkeleton,
} from "@/components/states"
import { Badge } from "@/components/ui/badge"
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import {
  ChartContainer,
  ChartTooltip,
  ChartTooltipContent,
} from "@/components/ui/chart"
import { useApi } from "@/lib/auth"
import {
  fmtAmount,
  fmtChange,
  fmtDate,
  fmtDateTime,
  fmtInt,
  fmtPercent,
} from "@/lib/format"
import type {
  MerchantProfile,
  ProfileEligibility,
  ProfileMetrics,
} from "@/lib/profiling-types"

export const ELIGIBILITY_LABEL: Record<ProfileEligibility, string> = {
  eligible: "Ready for grouping",
  insufficient_history: "Needs 30 days of history",
  inactive: "No activity in this window",
  constant_activity: "No variation in daily counts",
}

export function ProfileIndicators({ metrics }: { metrics: ProfileMetrics }) {
  const items = [
    ["Transactions", fmtInt(metrics.transaction_count)],
    ["Total value", fmtAmount(metrics.total_amount)],
    ["Average amount", fmtAmount(metrics.average_amount)],
    ["Rejection rate", fmtPercent(metrics.declined_rate)],
    ["Active days / 30", fmtInt(metrics.active_days)],
    ["Transactions / day", fmtAmount(metrics.average_daily_transactions)],
    ["Daily variability (CV)", fmtAmount(metrics.daily_count_variability)],
    ["7-day activity change", fmtChange(metrics.seven_day_growth_percent)],
  ]
  return (
    <dl className="grid grid-cols-2 gap-3 lg:grid-cols-4">
      {items.map(([label, value]) => (
        <div key={label} className="rounded-xl border bg-card p-4">
          <dt className="text-xs text-muted-foreground">{label}</dt>
          <dd className="mt-2 text-xl font-semibold break-words tabular-nums">
            {value}
          </dd>
        </div>
      ))}
    </dl>
  )
}

export function PatternChart({
  centroid,
  startDate,
  overlays = [],
  compact = false,
}: {
  centroid: number[]
  startDate: string
  overlays?: MerchantProfile[]
  compact?: boolean
}) {
  const data = centroid.map((value, index) => ({
    day: format(addDays(parseISO(startDate), index), "d MMM"),
    prototype: value,
    ...Object.fromEntries(
      overlays.map((profile, i) => [
        `merchant${i}`,
        profile.normalized_counts[index],
      ])
    ),
  }))
  const config = {
    prototype: { label: "Group prototype", color: "var(--chart-1)" },
    ...Object.fromEntries(
      overlays.map((profile, i) => [
        `merchant${i}`,
        { label: profile.merchant_id, color: `var(--chart-${(i % 4) + 2})` },
      ])
    ),
  }
  return (
    <ChartContainer
      config={config}
      className={`aspect-auto w-full ${compact ? "h-28" : "h-72"}`}
    >
      <LineChart
        data={data}
        accessibilityLayer
        margin={{ top: 8, right: 12, bottom: 4, left: 0 }}
      >
        {!compact && <CartesianGrid vertical={false} />}
        <XAxis
          dataKey="day"
          hide={compact}
          tickLine={false}
          axisLine={false}
          minTickGap={36}
        />
        <YAxis
          hide={compact}
          tickLine={false}
          axisLine={false}
          width={40}
          tickFormatter={(v: number) => v.toFixed(1)}
        />
        <ChartTooltip content={<ChartTooltipContent />} />
        <Line
          dataKey="prototype"
          type="linear"
          stroke="var(--color-prototype)"
          strokeWidth={3}
          dot={false}
          isAnimationActive={!prefersReducedMotion()}
        />
        {overlays.map((profile, i) => (
          <Line
            key={profile.merchant_id}
            dataKey={`merchant${i}`}
            type="linear"
            stroke={`var(--color-merchant${i})`}
            strokeWidth={1.5}
            strokeDasharray="5 3"
            dot={false}
            isAnimationActive={false}
          />
        ))}
      </LineChart>
    </ChartContainer>
  )
}

export function MerchantProfilePanel({ merchantId }: { merchantId: string }) {
  const api = useApi()
  const query = useQuery({
    queryKey: ["merchant-profile", merchantId],
    queryFn: ({ signal }) => api.merchantProfile(merchantId, signal),
  })
  const profile = query.data
  const membership = profile?.membership
  return (
    <Card>
      <CardHeader>
        <CardTitle>Merchant profile</CardTitle>
        <CardDescription>
          Latest 30 days across all payment channels and data splits. This
          profile uses its own window, independently of the dashboard filters.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-5">
        {query.isPending ? (
          <TableSkeleton rows={3} />
        ) : query.isError && !profile ? (
          <ErrorState
            compact
            error={query.error}
            onRetry={() => query.refetch()}
          />
        ) : profile ? (
          <>
            <StaleBanner query={query} />
            <div className="flex flex-wrap items-center gap-2 text-sm">
              <span>
                {fmtDate(profile.start_date)} – {fmtDate(profile.end_date)}
              </span>
              {profile.latest_day_provisional && (
                <Badge variant="outline">Latest day in progress</Badge>
              )}
              <Badge variant="secondary">
                {ELIGIBILITY_LABEL[profile.eligibility]}
              </Badge>
              {membership?.cluster_id ? (
                <Link
                  className="font-medium text-primary underline underline-offset-4"
                  to={`/profiling/clusters/${membership.cluster_id}?run_id=${membership.run_id}`}
                >
                  Group {membership.cluster_id}
                </Link>
              ) : (
                <Link className="underline underline-offset-4" to="/profiling">
                  View merchant groups
                </Link>
              )}
            </div>
            <p className="text-xs text-muted-foreground">
              Live profile refreshed{" "}
              {fmtDateTime(new Date(query.dataUpdatedAt).toISOString())}.
              {membership
                ? ` Group assignment uses data as of ${fmtDateTime(membership.cutoff_at)}.`
                : " Group assignment pending."}
              {profile.context?.freshness.state !== "current" &&
                " Transaction processing may still be catching up."}
            </p>
            <ProfileIndicators metrics={profile.metrics} />
            <div>
              <h3 className="mb-2 text-sm font-medium">
                Daily transactions · actual counts
              </h3>
              <TrendChart
                items={profile.series}
                metric="transaction_count"
                granularity="daily"
              />
            </div>
          </>
        ) : (
          <EmptyState compact title="Profile not available yet" />
        )}
      </CardContent>
    </Card>
  )
}
