import { keepPreviousData, useQuery } from "@tanstack/react-query"
import { ChevronRightIcon, CpuIcon, SirenIcon } from "lucide-react"
import { Link } from "react-router"

import { AnomalyTypeBadge, CriticalityBadge } from "@/components/badges"
import { Alert, AlertAction, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { useApi } from "@/lib/auth"
import { useFilterLink, useFilters } from "@/lib/filters"
import { CRITICALITY_ORDER, fmtDate } from "@/lib/format"

/** "What needs attention first" strip at the top of the overview and merchant pages. */
export function AnomalyAttention({ merchantId }: { merchantId?: string }) {
  const api = useApi()
  const { filters } = useFilters()
  const link = useFilterLink()
  const scoped = merchantId ? { ...filters, merchant_id: merchantId } : filters
  const query = useQuery({
    queryKey: ["anomalies", scoped, null, null, 0, 50],
    queryFn: ({ signal }) => api.anomalies(scoped, { limit: 50 }, signal),
    placeholderData: keepPreviousData,
  })
  const data = query.data
  if (!data) return null
  if (data.availability === "not_configured") {
    return (
      <Alert>
        <CpuIcon />
        <AlertTitle>Anomaly detection engine not connected</AlertTitle>
        <AlertDescription>
          The backend reports “{data.message}”. Activity monitoring below is live; detected anomalies will appear here automatically once the model is integrated.
        </AlertDescription>
      </Alert>
    )
  }
  const top = [...data.items]
    .sort((a, b) => CRITICALITY_ORDER.indexOf(a.criticality) - CRITICALITY_ORDER.indexOf(b.criticality) || b.score - a.score)
    .slice(0, 3)
  if (!top.length)
    return (
      <Alert>
        <SirenIcon />
        <AlertTitle>No anomalies detected in this period</AlertTitle>
        <AlertDescription>The detection engine found no unusual merchant activity for the current filters.</AlertDescription>
      </Alert>
    )
  return (
    <Alert variant="destructive">
      <SirenIcon />
      <AlertTitle>
        {data.total ?? data.items.length} anomal{(data.total ?? data.items.length) === 1 ? "y" : "ies"} need review
      </AlertTitle>
      <AlertDescription>
        <ul className="mt-1 flex flex-col gap-1.5">
          {top.map((a) => (
            <li key={a.id} className="flex flex-wrap items-center gap-2 text-foreground">
              <CriticalityBadge value={a.criticality} />
              <Link to={link(`/anomalies/${encodeURIComponent(a.id)}`)} className="font-medium hover:underline">
                {a.merchant_id}
              </Link>
              <AnomalyTypeBadge value={a.anomaly_type} />
              <span className="text-muted-foreground">{fmtDate(a.period.start_date)}</span>
            </li>
          ))}
        </ul>
      </AlertDescription>
      <AlertAction>
        <Button size="sm" variant="outline" nativeButton={false} render={<Link to={link("/anomalies", merchantId ? { merchant_id: merchantId } : {})} />}>
          Review all
          <ChevronRightIcon data-icon="inline-end" />
        </Button>
      </AlertAction>
    </Alert>
  )
}
