// Uniform interface states used by every screen:
// loading → skeleton, empty → explanation, error → retry, unavailable (HTTP 503 /
// backend down) → service notice, stale → cached data kept with a warning banner.

import type { UseQueryResult } from "@tanstack/react-query"
import {
  CircleAlertIcon,
  CloudOffIcon,
  InboxIcon,
  RefreshCwIcon,
  SearchXIcon,
  TriangleAlertIcon,
} from "lucide-react"
import type * as React from "react"

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Empty, EmptyContent, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from "@/components/ui/empty"
import { Skeleton } from "@/components/ui/skeleton"
import { ApiError } from "@/lib/api"
import { fmtRelative } from "@/lib/format"

export function errorInfo(error: unknown) {
  if (error instanceof ApiError) {
    switch (error.kind) {
      case "network":
        return {
          kind: "unavailable" as const,
          title: "Monitoring service unreachable",
          description: "The backend did not answer. Check that the platform containers are running, then retry.",
        }
      case "unavailable":
        return {
          kind: "unavailable" as const,
          title: "Data temporarily unavailable",
          description: `${error.message}. The database or pipeline may still be starting.`,
        }
      case "not_found":
        return { kind: "not_found" as const, title: "Not found", description: error.message }
      case "invalid":
        return { kind: "error" as const, title: "Invalid selection", description: error.message }
      default:
        return { kind: "error" as const, title: "Something went wrong", description: error.message }
    }
  }
  return { kind: "error" as const, title: "Something went wrong", description: String((error as Error)?.message ?? error) }
}

export function ErrorState({
  error,
  onRetry,
  compact = false,
}: {
  error: unknown
  onRetry?: () => void
  compact?: boolean
}) {
  const info = errorInfo(error)
  const Icon = info.kind === "unavailable" ? CloudOffIcon : info.kind === "not_found" ? SearchXIcon : CircleAlertIcon
  return (
    <Empty className={compact ? "py-6" : "border border-dashed"} role="alert">
      <EmptyHeader>
        <EmptyMedia variant="icon">
          <Icon />
        </EmptyMedia>
        <EmptyTitle>{info.title}</EmptyTitle>
        <EmptyDescription>{info.description}</EmptyDescription>
      </EmptyHeader>
      {onRetry && info.kind !== "not_found" && (
        <EmptyContent>
          <Button variant="outline" size="sm" onClick={onRetry}>
            <RefreshCwIcon data-icon="inline-start" />
            Retry
          </Button>
        </EmptyContent>
      )}
    </Empty>
  )
}

export function EmptyState({
  title,
  description,
  action,
  icon: Icon = InboxIcon,
  compact = false,
}: {
  title: string
  description?: React.ReactNode
  action?: React.ReactNode
  icon?: React.ComponentType
  compact?: boolean
}) {
  return (
    <Empty className={compact ? "py-6" : "border border-dashed"}>
      <EmptyHeader>
        <EmptyMedia variant="icon">
          <Icon />
        </EmptyMedia>
        <EmptyTitle>{title}</EmptyTitle>
        {description && <EmptyDescription>{description}</EmptyDescription>}
      </EmptyHeader>
      {action && <EmptyContent>{action}</EmptyContent>}
    </Empty>
  )
}

/** Shown when a refetch failed but older data is still on screen. */
export function StaleBanner({ query }: { query: Pick<UseQueryResult, "isRefetchError" | "dataUpdatedAt" | "refetch" | "error"> }) {
  if (!query.isRefetchError) return null
  return (
    <Alert variant="destructive" className="mb-4">
      <TriangleAlertIcon />
      <AlertTitle>Showing data from {fmtRelative(query.dataUpdatedAt)}</AlertTitle>
      <AlertDescription>
        The latest refresh failed ({errorInfo(query.error).title.toLowerCase()}). Figures below may be out of date.
        <Button variant="link" className="h-auto p-0" onClick={() => query.refetch()}>
          Retry now
        </Button>
      </AlertDescription>
    </Alert>
  )
}

/**
 * Renders the right state for a react-query result and hands the data to children.
 * Keeps showing data during background refetches (with a stale banner on failure).
 */
export function QueryView<T>({
  query,
  loading,
  isEmpty,
  empty,
  children,
}: {
  query: UseQueryResult<T>
  loading?: React.ReactNode
  isEmpty?: (data: T) => boolean
  empty?: React.ReactNode
  children: (data: T) => React.ReactNode
}) {
  if (query.isPending) return <>{loading ?? <Skeleton className="h-40 w-full" />}</>
  if (query.isError && query.data === undefined) return <ErrorState error={query.error} onRetry={() => query.refetch()} />
  const data = query.data as T
  if (isEmpty?.(data)) return <>{empty ?? <EmptyState title="No data" description="Nothing matches the current filters." />}</>
  return <>{children(data)}</>
}

export function TableSkeleton({ rows = 8, columns = 6 }: { rows?: number; columns?: number }) {
  return (
    <div className="flex flex-col gap-2" aria-busy="true" aria-label="Loading">
      {Array.from({ length: rows }).map((_, row) => (
        <div key={row} className="flex gap-3">
          {Array.from({ length: columns }).map((_, col) => (
            <Skeleton key={col} className="h-7 flex-1" />
          ))}
        </div>
      ))}
    </div>
  )
}
