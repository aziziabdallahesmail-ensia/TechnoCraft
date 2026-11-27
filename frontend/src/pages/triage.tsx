import { useQuery } from "@tanstack/react-query"
import { ArrowRightIcon, ChevronDownIcon, InfoIcon, StoreIcon } from "lucide-react"
import * as React from "react"
import { Link } from "react-router"

import { PageHeader } from "@/components/app-shell"
import { Recommendations, TopDrivers, VerdictBadge } from "@/components/root-cause"
import { Meter } from "@/components/motion"
import { ErrorState } from "@/components/states"
import { Button } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Skeleton } from "@/components/ui/skeleton"
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip"
import { useApi } from "@/lib/auth"
import { useFilterLink, useUrlState } from "@/lib/filters"
import { fmtDate, fmtMoney } from "@/lib/format"
import type { IncidentStatus, TriageIncident } from "@/lib/types"
import { cn } from "cn"

const STATUS_COLOR: Record<IncidentStatus, string> = {
  Ongoing: "var(--status-critical)",
  Recovering: "var(--status-warning)",
  Resolved: "var(--status-good)",
}

const STATUS_HINT: Record<IncidentStatus, string> = {
  Ongoing: "still abnormal",
  Recovering: "ended 1–2 days ago",
  Resolved: "ended 3+ days ago",
}

const COMPONENT_LABEL: Record<string, string> = {
  impact: "Money at stake",
  urgency: "Urgency",
  confidence: "Confidence",
  breadth: "Merchants involved",
  actionability: "Can be acted on",
}

export function IncidentStatusBadge({ status }: { status: IncidentStatus }) {
  return (
    <span className="inline-flex items-center gap-1.5 text-xs font-medium">
      <span className="size-2 rounded-full" style={{ background: STATUS_COLOR[status] }} aria-hidden />
      {status}
    </span>
  )
}

function IncidentRow({ incident, open, onToggle, index }: { incident: TriageIncident; open: boolean; onToggle: () => void; index: number }) {
  const link = useFilterLink()
  const period = incident.start === incident.end ? fmtDate(incident.start) : `${fmtDate(incident.start)} – ${fmtDate(incident.end)}`
  const resolved = incident.status === "Resolved"
  const ai = incident.root_cause_ai
  return (
    <li className={cn("rounded-xl border bg-card transition-colors", open && "bg-tile/40", resolved && "opacity-75")}>
      <button type="button" onClick={onToggle} aria-expanded={open} className="flex w-full items-center gap-4 px-4 py-3.5 text-left">
        <span className="w-7 shrink-0 font-mono text-sm text-muted-foreground tabular-nums">#{incident.rank}</span>
        <span className="flex min-w-0 flex-1 flex-col gap-1">
          <span className="truncate font-semibold">{incident.title}</span>
          <span className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground">
            <IncidentStatusBadge status={incident.status} />
            <span>{period}</span>
            <span>{incident.owner}</span>
            {incident.root_cause_ai && <VerdictBadge verdict={incident.root_cause_ai.verdict} className="h-5 text-[11px]" />}
          </span>
        </span>
        <span className="hidden shrink-0 flex-col items-end sm:flex">
          <span className="font-mono text-sm font-semibold tabular-nums">{fmtMoney(incident.impact_dzd)}</span>
          <span className="text-xs text-muted-foreground">at stake</span>
        </span>
        <Tooltip>
          <TooltipTrigger render={<span className="flex w-14 shrink-0 cursor-help flex-col items-end" />}>
            <span className="font-mono text-lg font-bold tabular-nums">{Math.round(incident.priority_score)}</span>
            <span className="text-xs text-muted-foreground">priority</span>
          </TooltipTrigger>
          <TooltipContent className="w-64">
            <div className="flex flex-col gap-1.5">
              <span className="font-medium">Why this rank</span>
              {Object.entries(incident.priority_components).map(([key, value], i) => (
                <div key={key} className="grid grid-cols-[7.5rem_1fr] items-center gap-2">
                  <span>{COMPONENT_LABEL[key] ?? key}</span>
                  <Meter value={value} index={index * 5 + i} color="currentColor" />
                </div>
              ))}
            </div>
          </TooltipContent>
        </Tooltip>
        <ChevronDownIcon className={cn("size-4 shrink-0 text-muted-foreground transition-transform", open && "rotate-180")} />
      </button>
      {open && (
        <div className="grid grid-cols-1 gap-6 border-t px-4 py-4 lg:grid-cols-[1.2fr_1fr]">
          <div className="flex flex-col gap-3">
            <span className="text-[0.7rem] font-semibold tracking-[0.08em] text-muted-foreground uppercase">What to do</span>
            {ai ? (
              <Recommendations items={ai.recommendations} compact />
            ) : (
              <ol className="flex list-decimal flex-col gap-1.5 pl-5 text-sm">
                {incident.first_steps.map((step) => (
                  <li key={step}>{step}</li>
                ))}
              </ol>
            )}
            <div className="flex flex-wrap items-center gap-1.5 pt-1">
              {incident.anomaly_ids[0] && (
                <Button size="sm" nativeButton={false} render={<Link to={link(`/anomalies/${encodeURIComponent(incident.anomaly_ids[0])}`)} />}>
                  Open the explanation
                  <ArrowRightIcon data-icon="inline-end" />
                </Button>
              )}
              {incident.merchants.slice(0, 4).map((m) => (
                <Button key={m} variant="ghost" size="sm" nativeButton={false} render={<Link to={link(`/merchants/${encodeURIComponent(m)}`, { merchant_id: null })} />}>
                  <StoreIcon data-icon="inline-start" />
                  {m}
                </Button>
              ))}
              {incident.merchants.length > 4 && <span className="text-xs text-muted-foreground">+{incident.merchants.length - 4} more</span>}
            </div>
          </div>
          {ai && (
            <div className="flex flex-col gap-3">
              <span className="text-[0.7rem] font-semibold tracking-[0.08em] text-muted-foreground uppercase">Root cause</span>
              <span className="text-base font-semibold">
                {ai.verdict.label} <span className="text-sm font-normal text-muted-foreground">· {ai.verdict.confidence.toLowerCase()} confidence</span>
              </span>
              <TopDrivers drivers={ai.drivers} />
            </div>
          )}
        </div>
      )}
    </li>
  )
}

export function TriagePage() {
  const api = useApi()
  const [asOf, setAsOf] = useUrlState<string>("as_of", "")
  const [showResolved, setShowResolved] = useUrlState<string>("resolved", "")
  const [opened, setOpened] = React.useState<string | null | undefined>(undefined)
  const queue = useQuery({
    queryKey: ["triage", asOf],
    queryFn: ({ signal }) => api.triage(asOf || null, signal),
    refetchInterval: false,
  })
  const q = queue.data
  const active = q ? q.incidents.filter((i) => i.status !== "Resolved") : []
  const resolved = q ? q.incidents.filter((i) => i.status === "Resolved") : []
  const openImpact = active.reduce((sum, i) => sum + i.impact_dzd, 0)
  // the most urgent open incident starts expanded; the operator decides the rest
  const expanded = opened === undefined ? (active[0]?.incident_id ?? null) : opened
  const toggle = (id: string) => setOpened(expanded === id ? null : id)
  const list = showResolved ? [...active, ...resolved] : active
  return (
    <>
      <PageHeader
        title="Triage queue"
        description="What to handle first. Each line is one incident; open it to see what to do."
        actions={
          <>
            <label className="flex items-center gap-2 text-sm text-muted-foreground">
              As of
              <Input
                type="date"
                className="h-9 w-40"
                value={asOf || q?.as_of || ""}
                min={q?.first_date}
                max={q?.last_date}
                onChange={(event) => setAsOf(event.target.value || null)}
                aria-label="Show the queue as it was on this date"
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
          <Skeleton className="h-16 w-full" />
          <Skeleton className="h-64 w-full" />
        </>
      ) : queue.isError ? (
        <ErrorState error={queue.error} onRetry={() => queue.refetch()} />
      ) : (
        q && (
          <>
            <Card>
              <CardContent className="flex flex-wrap items-center gap-x-8 gap-y-3">
                {(["Ongoing", "Recovering", "Resolved"] as IncidentStatus[]).map((s) => (
                  <div key={s} className="flex items-center gap-3">
                    <span className="size-2.5 rounded-full" style={{ background: STATUS_COLOR[s] }} />
                    <span className="text-2xl font-bold tabular-nums">{q.status_counts[s] ?? 0}</span>
                    <span className="flex flex-col leading-tight">
                      <span className="text-sm font-medium">{s}</span>
                      <span className="text-xs text-muted-foreground">{STATUS_HINT[s]}</span>
                    </span>
                  </div>
                ))}
                <div className="ml-auto flex flex-col items-end leading-tight">
                  <span className="text-2xl font-bold tabular-nums">{fmtMoney(openImpact)}</span>
                  <span className="text-xs text-muted-foreground">at stake in open incidents</span>
                </div>
              </CardContent>
            </Card>

            <div className="flex items-center justify-between gap-3">
              <h2 className="text-base font-semibold">
                {active.length ? `${active.length} open incident${active.length > 1 ? "s" : ""}` : "No open incident"}
                <span className="ml-2 text-sm font-normal text-muted-foreground">as of {fmtDate(q.as_of)}</span>
              </h2>
              <Tooltip>
                <TooltipTrigger className="inline-flex items-center gap-1.5 text-xs text-muted-foreground hover:text-foreground">
                  <InfoIcon className="size-3.5" />
                  How is this ranked?
                </TooltipTrigger>
                <TooltipContent className="max-w-80">
                  Priority (0–100) weighs the money at stake (35%), urgency (25%), how sure the engine is (20%), how many merchants are involved (10%) and how directly a team can act
                  (10%). The queue only uses data available on the chosen date.
                </TooltipContent>
              </Tooltip>
            </div>

            {list.length === 0 ? (
              <p className="rounded-xl border border-dashed p-6 text-center text-sm text-muted-foreground">Nothing needs attention on this date.</p>
            ) : (
              <ul className="flex flex-col gap-2">
                {list.map((incident, i) => (
                  <IncidentRow key={incident.incident_id} incident={incident} index={i} open={expanded === incident.incident_id} onToggle={() => toggle(incident.incident_id)} />
                ))}
              </ul>
            )}

            {resolved.length > 0 && (
              <Button variant="ghost" size="sm" className="self-start" onClick={() => setShowResolved(showResolved ? null : "1")}>
                <ChevronDownIcon data-icon="inline-start" className={cn("transition-transform", showResolved && "rotate-180")} />
                {showResolved ? "Hide" : "Show"} {resolved.length} resolved incident{resolved.length > 1 ? "s" : ""}
              </Button>
            )}
          </>
        )
      )}
    </>
  )
}

