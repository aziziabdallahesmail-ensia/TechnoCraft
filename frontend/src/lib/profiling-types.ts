import type { Context, GroupMetrics, Metrics, TrendPoint } from "@/lib/types"

export type ProfileEligibility =
  "eligible" | "insufficient_history" | "inactive" | "constant_activity"

export interface ProfileMetrics extends Metrics {
  active_days: number
  average_daily_transactions: number
  daily_count_variability: number | null
  seven_day_growth_percent: number | null
}

export interface MerchantProfile {
  merchant_id: string
  start_date: string
  end_date: string
  first_seen: string
  last_transaction_at: string
  latest_day_provisional: boolean
  eligibility: ProfileEligibility
  metrics: ProfileMetrics
  series: TrendPoint[]
  normalized_counts: number[]
  channel_breakdown: GroupMetrics[]
  category_breakdown: GroupMetrics[]
  context: Context | null
  membership: {
    run_id: number
    cluster_id: number | null
    distance: number | null
    cutoff_at: string
    eligibility: ProfileEligibility
  } | null
}

export interface ProfilingRun {
  id: number
  version: string
  state: "completed" | "insufficient_data"
  start_date: string
  end_date: string
  cutoff_at: string
  created_at: string
  cluster_count: number
  merchant_count: number
  duration_ms: number
  latest_day_provisional: boolean
  silhouette_score: number | null
  candidate_scores: Record<string, number>
  config: Record<string, unknown>
}

export interface ClusterSummary {
  cluster_id: number
  name: string
  member_count: number
  centroid: number[]
  metrics: ProfileMetrics
  channel_breakdown: GroupMetrics[]
  category_breakdown: GroupMetrics[]
  representative_merchant_id: string
}

export interface ProfilingOverview {
  refresh_interval_seconds: number
  state:
    "warming_up" | "current" | "catching_up" | "stale" | "insufficient_data"
  run: ProfilingRun | null
  worker_heartbeat_at: string | null
  error_code: string | null
  input_changed: boolean
  unclustered_counts: Record<string, number>
  clusters: ClusterSummary[]
}

export interface ClusterDetail {
  run: ProfilingRun
  cluster: ClusterSummary
  total: number
  limit: number
  offset: number
  items: { profile: MerchantProfile; distance: number }[]
}
