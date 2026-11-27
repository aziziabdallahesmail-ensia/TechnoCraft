// TypeScript mirrors of backend/src/technocraft_backend/schemas.py.
// Amounts are exact decimal strings in JSON (Pydantic Decimal).

export type Dimension =
  "merchant_id" | "merchant_category" | "payment_channel" | "transaction_status"
export type Granularity = "daily" | "hourly"
export type SourceSplit = "train" | "test" | "live"
export type AnomalyType =
  | "DROP_VOLUME"
  | "SPIKE_AMOUNT"
  | "SPIKE_DECLINED"
  | "INTERRUPTION"
  | "ATYPICAL_SURGE"
export type Criticality = "low" | "medium" | "high" | "critical"
export type FreshnessState = "current" | "stale" | "catching_up" | "empty"

export interface ActivityFilters {
  merchant_id?: string | null
  start_date?: string | null
  end_date?: string | null
  merchant_category?: string | null
  payment_channel?: string | null
  transaction_status?: string | null
  source_split?: SourceSplit | null
}

export interface Coverage {
  start_date: string | null
  end_date: string | null
}

export interface Freshness {
  latest_transaction_at: string | null
  last_processed_at: string | null
  last_published_at: string | null
  worker_heartbeat_at: string | null
  state: FreshnessState
  data_available: boolean
}

export interface Context {
  version: string
  timezone: string
  filters: ActivityFilters
  coverage: Coverage
  freshness: Freshness
}

export interface Metrics {
  transaction_count: number
  total_amount: string
  average_amount: string | null
  active_merchants: number
  accepted_count: number
  declined_count: number
  declined_rate: number | null
}

export interface Summary {
  context: Context
  current: Metrics
  previous: Metrics
  previous_period: Coverage
  change_percent: Record<keyof Metrics, number | null>
}

export interface TrendPoint extends Metrics {
  timestamp: string
}

export interface Trends {
  context: Context
  granularity: Granularity
  items: TrendPoint[]
}

export interface GroupMetrics extends Metrics {
  key: string
}

export interface Breakdown {
  context: Context
  group_by: Dimension
  total_groups: number
  items: GroupMetrics[]
}

export interface FilterOptions {
  context: Context
  merchant_ids: string[]
  merchant_categories: string[]
  payment_channels: string[]
  transaction_statuses: string[]
  source_splits: string[]
}

export interface Merchant extends Metrics {
  merchant_id: string
  merchant_categories: string[]
  payment_channels: string[]
  last_transaction_at: string | null
}

export interface Page<T> {
  context: Context
  total: number
  limit: number
  offset: number
  items: T[]
}

export type MerchantList = Page<Merchant>

export interface MerchantDetail {
  merchant: Merchant
  summary: Summary
  status_breakdown: GroupMetrics[]
  channel_breakdown: GroupMetrics[]
}

export interface Transaction {
  transaction_id: number
  merchant_id: string
  timestamp: string
  transaction_day: string
  amount: string
  payment_channel: string
  transaction_status: string
  merchant_category: string
  quality_flags: string[]
  source_split: SourceSplit
  processing_state: "pending" | "published"
}

export type TransactionList = Page<Transaction>

export type ContextLevel = "higher" | "lower" | "usual"

/** GET /transactions/{id}/context — computed by the backend. */
export interface TransactionContext {
  source_id: number
  merchant_id: string
  day: string
  baseline_start: string
  baseline_end: string
  baseline_days: number
  usual: Metrics
  same_day: Metrics
  usual_transactions_per_day: number | null
  amount_ratio: number | null
  amount_level: ContextLevel | null
  volume_ratio: number | null
  volume_level: ContextLevel | null
  rejection_rate_change: number | null
  rejection_level: ContextLevel | null
}

export interface TransactionDetail {
  version: string
  source_id: number
  canonical_id: number | null
  is_duplicate: boolean
  processing_state: string
  reason: string | null
  quality_flags: string[]
  transaction: Transaction | null
}

export interface TransactionFeatures {
  source_id: number
  canonical_id: number | null
  state: string
  reason: string | null
  quality_flags: string[]
  published_at: string | null
  version: string
  features: Record<string, number> | null
}

export interface Anomaly {
  id: string
  merchant_id: string
  period: Coverage
  anomaly_type: AnomalyType
  score: number
  criticality: Criticality
  run_id?: string | null
  cutoff?: string | null
}

export interface DetectionStatus {
  mode: "database" | "artifacts"
  state: string
  pending: boolean
  worker_state: string | null
  error_code: string | null
  completed_through: string | null
  target_cutoff: string
  completed_at: string | null
  run_id: string | null
  training_cutoff: string | null
  reference_update_required: number
}

export interface TransactionDetection {
  state:
    | "pending"
    | "awaiting_day_close"
    | "evaluated"
    | "excluded_model_input"
    | "reference_update_required"
    | "evaluation_only"
  unit: "merchant_day"
  day: string | null
  run_id: string | null
  result: {
    score: number
    is_anomaly: boolean
    episode_id: string | null
    signal: string | null
  } | null
}

export interface AnomalyExplanation {
  affected_indicator: string
  observed_value: string
  reference_value: string
  contributing_factors: string[]
  explanation: string
}

export interface AnomalyList {
  availability: "not_configured" | "available" | string
  message: string
  total: number | null
  items: Anomaly[]
  limit: number
  offset: number
}

export interface Operator {
  subject: string
  authentication: "backend_token"
  role: "operator" | "admin"
}

export interface FeatureSchema {
  version: string
  checksum: string
  timezone: string
  features: { name: string; dtype: string }[]
  category_mapping: Record<string, Record<string, string>>
}

export interface PipelineStatus {
  version: string
  source_transactions: number
  ingested_labels: number
  source_labels: number
  cleaned_transactions: number
  pending_publications: number
  records: Record<string, number>
  events: Record<string, number>
  workers: {
    consumer_group: string
    version: string
    heartbeat_at: string
    state: string
    retry_count: number
    error_code: string | null
  }[]
  processing_p95_ms: number | null
  consumer_lag: {
    state: string
    total?: number
    partitions?: {
      topic: string
      partition: number
      committed_offset: number
      earliest_offset: number
      latest_offset: number
      lag: number
      retention_gap: boolean
    }[]
  }
  replication_slot: {
    state?: string
    active?: boolean
    wal_status?: string
    retained_wal_bytes?: number
  }
  connector: { state: string | null; tasks?: { id: number; state: string }[] }
  unprocessed_source_transactions: number
  backfill_state: "caught_up" | "catching_up"
}
