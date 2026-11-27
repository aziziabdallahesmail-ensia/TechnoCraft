import { useQuery } from "@tanstack/react-query"
import { ArrowRightIcon, ListChecksIcon, SirenIcon, StoreIcon } from "lucide-react"
import { Link } from "react-router"

import { PageHeader } from "@/components/app-shell"
import { AnomalyTypeBadge } from "@/components/badges"
import { Meter, StatTile } from "@/components/motion"
import { ErrorState } from "@/components/states"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Skeleton } from "@/components/ui/skeleton"
import { useApi } from "@/lib/auth"
import { useFilterLink, useUrlState } from "@/lib/filters"
import { fmtAmount, fmtDate } from "@/lib/format"
import type { IncidentStatus, TriageIncident } from "@/lib/types"

const STATUS_COLOR: Record<IncidentStatus, string> = {
  Ongoing: "var(--status-critical)",
  Recovering: "var(--status-warning)",
  Resolved: "var(--status-good)",
}

const COMPONENT_LABEL: Record<string, string> = {
  impact: "Business impact",
  urgency: "Urgency",
  confidence: "Confidence",
  breadth: "Breadth",
  actionability: "Actionability",
}

export function IncidentStatusBadge({ status }: { status: IncidentStatus }) {
  return (
    <Badge variant="outline" className="gap-1.5" style={{ borderColor: STATUS_COLOR[status] }}>
      <span className="size-2 rounded-full" style={{ background: STATUS_COLOR[status] }} aria-hidden />
      {status}
    </Badge>
  )
}

function IncidentCard({ incident, weights, index }: { incident: TriageIncident; weights: Record<string, number>; index: number }) {
  const link = useFilterLink()
  const period = incident.start === incident.end ? fmtDate(incident.start) : `${fmtDate(incident.start)} – ${fmtDate(incident.end)}`
  return (
    <Card className="border-l-4" style={{ borderLeftColor: STATUS_COLOR[incident.status] }}>
      <CardHeader>
        <CardTitle className="flex flex-wrap items-center gap-2">
          <span className="font-mono text-muted-foreground">#{incident.rank}</span>
          {incident.title}
        </CardTitle>
        <CardDescription className="flex flex-wrap items-center gap-2">
          <Badge variant="secondary">{incident.scope}</Badge>
          <IncidentStatusBadge status={incident.status} />
          <AnomalyTypeBadge value={incident.official_type} />
          <span>
            {period} · {incident.days} day{incident.days > 1 ? "s" : ""} · owner: {incident.owner}
          </span>
        </CardDescription>
        <CardAction className="text-right">
          <div className="font-mono text-2xl font-bold tabular-nums">{incident.priority_score.toFixed(1)}</div>
          <div className="text-xs text-muted-foreground">priority / 100</div>
        </CardAction>
      </CardHeader>
      <CardContent className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        <div className="flex flex-col gap-3 text-sm">
          <div>
            <span className="text-muted-foreground">Estimated impact: </span>
            <span className="font-mono font-medium">{fmtAmount(incident.impact_dzd)} DZD</span>
          </div>
          {incident.channel && (
            <div>
              <span className="text-muted-foreground">Channel: </span>
              {incident.channel}
              {incident.window ? ` · ${incident.window}` : ""}
            </div>
          )}
          {incident.root_cause && <p className="leading-relaxed">{incident.root_cause}</p>}
          <div className="flex flex-wrap gap-1.5">
            {incident.merchants.slice(0, 12).map((m) => (
              <Button key={m} variant="outline" size="xs" nativeButton={false} render={<Link to={link(`/merchants/${encodeURIComponent(m)}`, { merchant_id: null })} />}>
                <StoreIcon data-icon="inline-start" />
                {m}
              </Button>
            ))}
            {incident.merchants.length > 12 && <span className="self-center text-xs text-muted-foreground">+{incident.merchants.length - 12} more</span>}
          </div>
        </div>
        <div className="flex flex-col gap-2.5">
          <span className="text-[0.7rem] font-semibold tracking-[0.08em] text-muted-foreground uppercase">Why this rank</span>
          {Object.entries(incident.priority_components).map(([key, value], i) => (
            <div key={key} className="grid grid-cols-[7.5rem_1fr_3.5rem] items-center gap-2 text-sm">
              <span>{COMPONENT_LABEL[key] ?? key}</span>
              <Meter value={value} index={index * 5 + i} />
              <span className="text-right font-mono text-xs text-muted-foreground tabular-nums">×{weights[key] ?? 0}</span>
            </div>
          ))}
        </div>
        <div className="flex flex-col gap-2">
          <span className="flex items-center gap-1.5 text-[0.7rem] font-semibold tracking-[0.08em] text-muted-foreground uppercase">
            <ListChecksIcon className="size-3.5" />
            First steps
          </span>
          <ol className="flex list-decimal flex-col gap-1.5 pl-5 text-sm">
            {incident.first_steps.map((step) => (
              <li key={step}>{step}</li>
            ))}
          </ol>
          <div className="mt-1 flex flex-wrap gap-1.5">
            {incident.anomaly_ids.slice(0, 4).map((id) => (
              <Button key={id} variant="secondary" size="xs" nativeButton={false} render={<Link to={link(`/anomalies/${encodeURIComponent(id)}`)} />}>
                {id}
                <ArrowRightIcon data-icon="inline-end" />
              </Button>
            ))}
          </div>
        </div>
      </CardContent>
    </Card>
  )
}

export function TriagePage() {
  const api = useApi()
  const [asOf, setAsOf] = useUrlState<string>("as_of", "")
  const queue = useQuery({
    queryKey: ["triage", asOf],
    queryFn: ({ signal }) => api.triage(asOf || null, signal),
    refetchInterval: false,
  })
  const q = queue.data
  const totalImpact = q ? q.incidents.filter((i) => i.status !== "Resolved").reduce((sum, i) => sum + i.impact_dzd, 0) : null
  return (
    <>
      <PageHeader
        title="Triage queue"
        description="What to handle first: anomalies grouped into incidents (network-wide or merchant) and ranked by priority."
        actions={
          <>
            <label className="flex items-center gap-2 text-sm text-muted-foreground">
              Replay as of
              <Input
                type="date"
                className="h-9 w-40"
                value={asOf || q?.as_of || ""}
                min={q?.first_date}
                max={q?.last_date}
                onChange={(event) => setAsOf(event.target.value || null)}
                aria-label="Replay the queue as of this date"
              />
            </label>
            {asOf && (
              <Button variant="outline" size="sm" onClick={() => setAsOf(null)}>
                Latest
              </Button>
            )}
          </>
        }
      />
      {queue.isPending ? (
        <>
          <Skeleton className="h-24 w-full" />
          <Skeleton className="h-64 w-full" />
        </>
      ) : queue.isError ? (
        <ErrorState error={queue.error} onRetry={() => queue.refetch()} />
      ) : (
        q && (
          <>
            <section className="grid grid-cols-2 gap-3 lg:grid-cols-4">
              <StatTile label="Ongoing" value={q.status_counts.Ongoing ?? 0} sub="still abnormal on the replay date" />
              <StatTile label="Recovering" value={q.status_counts.Recovering ?? 0} sub="ended 1–2 days ago" />
              <StatTile label="Resolved" value={q.status_counts.Resolved ?? 0} sub="ended 3+ days ago" />
              <StatTile label="Open impact" value={`${fmtAmount(totalImpact)} DZD`} sub="ongoing + recovering incidents" />
            </section>
            <Card>
              <CardContent className="flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
                <SirenIcon className="size-4" />
                <span className="font-mono">{q.formula}</span>
                <span>· as of {fmtDate(q.as_of)}, using only data up to that day.</span>
              </CardContent>
            </Card>
            {q.incidents.length === 0 ? (
              <p className="text-sm text-muted-foreground">No incident up to this date.</p>
            ) : (
              q.incidents.map((incident, i) => <IncidentCard key={incident.incident_id} incident={incident} weights={q.weights} index={i} />)
            )}
          </>
        )
      )}
    </>
  )
}
