import { useQuery } from "@tanstack/react-query"

import { Badge } from "@/components/ui/badge"
import { useApi } from "@/lib/auth"
import { fmtDate, fmtDateTime, humanize } from "@/lib/format"

export function DetectionFreshness() {
  const api = useApi()
  const query = useQuery({
    queryKey: ["detection-status"],
    queryFn: ({ signal }) => api.detectionStatus(signal),
    refetchInterval: 30_000,
  })
  const data = query.data
  if (!data)
    return (
      <p className="text-sm text-muted-foreground" role="status">
        {query.isError
          ? "Detection status unavailable"
          : "Checking detection status…"}
      </p>
    )
  return (
    <div
      className="mb-4 flex flex-wrap items-center gap-2 rounded-lg border px-3 py-2 text-sm"
      role="status"
    >
      <Badge variant={data.state === "current" ? "secondary" : "outline"}>
        Detection: {humanize(data.state)}
      </Badge>
      <span>
        {data.mode === "artifacts"
          ? "Saved evaluation artifacts"
          : data.completed_through
            ? `Evaluated through ${fmtDate(data.completed_through)} (Algiers)`
            : "Waiting for the first completed run"}
      </span>
      {data.pending && data.completed_through && (
        <span className="text-muted-foreground">
          Updated results pending; showing the last successful run.
        </span>
      )}
      {data.completed_at && (
        <span className="text-xs text-muted-foreground">
          Updated {fmtDateTime(data.completed_at)}
        </span>
      )}
      {data.run_id && (
        <span className="text-xs text-muted-foreground" title={data.run_id}>
          Run {data.run_id.slice(0, 8)}
        </span>
      )}
      {data.reference_update_required > 0 && (
        <span className="text-amber-700 dark:text-amber-400">
          {data.reference_update_required} records need a training reference
          review.
        </span>
      )}
      {data.error_code && (
        <span className="text-destructive">Latest run failed; retrying.</span>
      )}
    </div>
  )
}
