import { useQuery } from "@tanstack/react-query"
import { format, parseISO } from "date-fns"
import { ArrowRightIcon, LightbulbIcon, StoreIcon } from "lucide-react"
import { Link } from "react-router"
import { Bar, BarChart, CartesianGrid, Cell, XAxis, YAxis } from "recharts"

import { PageHeader } from "@/components/app-shell"
import { prefersReducedMotion, StatTile } from "@/components/motion"
import { ErrorState } from "@/components/states"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { ChartContainer, ChartTooltip, ChartTooltipContent, type ChartConfig } from "@/components/ui/chart"
import { Skeleton } from "@/components/ui/skeleton"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { useApi } from "@/lib/auth"
import { useFilterLink } from "@/lib/filters"
import { fmtDate, fmtInt, fmtPercent } from "@/lib/format"
import type { NetworkIncident, NetworkIncidents } from "@/lib/types"

function SimultaneousChart({ data }: { data: NetworkIncidents }) {
  const incidentDays = new Set(data.incidents.map((i) => i.date))
  const rows = data.simultaneous.map((d) => ({ ...d, holiday: data.holidays[d.date] ?? null }))
  const config = { merchants: { label: "Merchants flagged", color: "var(--chart-1)" } } satisfies ChartConfig
  return (
    <ChartContainer config={config} className="aspect-auto h-56 w-full">
      <BarChart data={rows} margin={{ left: 4, right: 12, top: 8 }} accessibilityLayer>
        <CartesianGrid vertical={false} />
        <XAxis dataKey="date" tickLine={false} axisLine={false} tickMargin={8} minTickGap={24} tickFormatter={(v: string) => format(parseISO(v), "d MMM")} />
        <YAxis tickLine={false} axisLine={false} width={32} allowDecimals={false} />
        <ChartTooltip
          cursor={false}
          content={
            <ChartTooltipContent
              labelFormatter={(_, payload) => {
                const p = payload?.[0]?.payload as { date?: string; holiday?: string | null } | undefined
                return p?.date ? `${format(parseISO(p.date), "EEE d MMM yyyy")}${p.holiday ? ` · ${p.holiday}` : ""}` : ""
              }}
              formatter={(value) => (
                <div className="flex w-full justify-between gap-4">
                  <span className="text-muted-foreground">Merchants flagged</span>
                  <span className="font-mono font-medium tabular-nums">{fmtInt(value as number)}</span>
                </div>
              )}
            />
          }
        />
        <Bar dataKey="merchants" radius={4} isAnimationActive={!prefersReducedMotion()}>
          {rows.map((r) => (
            <Cell key={r.date} fill={incidentDays.has(r.date) ? "var(--status-critical)" : r.holiday ? "var(--status-warning)" : "var(--color-merchants)"} />
          ))}
        </Bar>
      </BarChart>
    </ChartContainer>
  )
}

function HourlyRejections({ incident }: { incident: NetworkIncident }) {
  const hourly = incident.hourly
  if (!hourly) return null
  const rows = hourly.total.map((total, hour) => ({
    hour,
    rate: total ? hourly.declined[hour] / total : null,
    inWindow: hour >= incident.hour_start && hour <= incident.hour_end,
  }))
  const config = { rate: { label: "Rejection rate", color: "var(--chart-1)" } } satisfies ChartConfig
  return (
    <ChartContainer config={config} className="aspect-auto h-48 w-full">
      <BarChart data={rows} margin={{ left: 4, right: 12, top: 8 }} accessibilityLayer>
        <CartesianGrid vertical={false} />
        <XAxis dataKey="hour" tickLine={false} axisLine={false} tickMargin={6} tickFormatter={(h: number) => `${String(h).padStart(2, "0")}h`} />
        <YAxis tickLine={false} axisLine={false} width={40} tickFormatter={(v: number) => `${Math.round(v * 100)}%`} />
        <ChartTooltip
          cursor={false}
          content={
            <ChartTooltipContent
              labelFormatter={(_, payload) => {
                const h = payload?.[0]?.payload?.hour as number | undefined
                return h == null ? "" : `${String(h).padStart(2, "0")}:00–${String(h).padStart(2, "0")}:59`
              }}
              formatter={(value) => (
                <div className="flex w-full justify-between gap-4">
                  <span className="text-muted-foreground">Rejection rate (all merchants, this channel)</span>
                  <span className="font-mono font-medium tabular-nums">{fmtPercent(value as number | null)}</span>
                </div>
              )}
            />
          }
        />
        <Bar dataKey="rate" radius={3} isAnimationActive={!prefersReducedMotion()}>
          {rows.map((r) => (
            <Cell key={r.hour} fill={r.inWindow ? "var(--status-critical)" : "var(--color-rate)"} />
          ))}
        </Bar>
      </BarChart>
    </ChartContainer>
  )
}

function IncidentDetail({ incident }: { incident: NetworkIncident }) {
  const link = useFilterLink()
  const flagged = new Set(incident.flagged_merchants)
  const members = [...incident.members].sort((a, b) => b.member_evidence - a.member_evidence)
  const window = `${String(incident.hour_start).padStart(2, "0")}:00–${String(incident.hour_end).padStart(2, "0")}:59`
  return (
    <Card className="border-l-4" style={{ borderLeftColor: "var(--status-critical)" }}>
      <CardHeader>
        <CardTitle className="flex flex-wrap items-center gap-2">
          {incident.channel} rejections
          <Badge variant="secondary">{incident.kind.replaceAll("_", " ").toLowerCase()}</Badge>
        </CardTitle>
        <CardDescription>
          {fmtDate(incident.date)} · {window} · {incident.incident_id}
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-5">
        <section className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          <StatTile label="Rejected in window" value={fmtPercent(incident.rate_in_window)} sub={`${fmtInt(incident.declined_in_window)} of ${fmtInt(incident.tx_in_window)} payments`} />
          <StatTile label="Same day, other hours" value={fmtPercent(incident.rate_outside_window)} sub={`usual rate ${fmtPercent(incident.baseline_rate)}`} />
          <StatTile label="Merchants impacted" value={`${incident.merchants_impacted} / ${incident.merchants_with_traffic}`} sub="with traffic on this channel" />
          <StatTile label="Network evidence" value={incident.network_evidence.toFixed(1)} sub={`scan statistic ${incident.scan_llr.toFixed(0)}`} />
        </section>
        {incident.root_cause_hypothesis && (
          <p className="flex gap-2 rounded-lg bg-tile p-3 text-sm leading-relaxed">
            <LightbulbIcon className="mt-0.5 size-4 shrink-0" />
            {incident.root_cause_hypothesis}
          </p>
        )}
        <div className="flex flex-col gap-2">
          <h3 className="text-sm font-semibold">Rejection rate by hour on {fmtDate(incident.date)}</h3>
          <HourlyRejections incident={incident} />
          <p className="text-xs text-muted-foreground">Red bars: the incident window found by the network scan.</p>
        </div>
        <div className="overflow-x-auto rounded-lg border">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead className="pl-4">Merchant</TableHead>
                <TableHead className="text-right">Payments in window</TableHead>
                <TableHead className="text-right">Rejected</TableHead>
                <TableHead className="text-right">Evidence</TableHead>
                <TableHead>Status</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {members.map((m) => (
                <TableRow key={m.merchant_id}>
                  <TableCell className="pl-4">
                    <Link className="font-medium hover:underline" to={link(`/merchants/${encodeURIComponent(m.merchant_id)}`, { merchant_id: null })}>
                      {m.merchant_id}
                    </Link>
                  </TableCell>
                  <TableCell className="text-right font-mono tabular-nums">{fmtInt(m.tx_in_window)}</TableCell>
                  <TableCell className="text-right font-mono tabular-nums">{fmtInt(m.declined_in_window)}</TableCell>
                  <TableCell className="text-right font-mono tabular-nums">{m.member_evidence.toFixed(2)}</TableCell>
                  <TableCell>
                    {flagged.has(m.merchant_id) ? (
                      <Badge variant="outline" style={{ borderColor: "var(--status-critical)" }}>
                        Flagged
                      </Badge>
                    ) : m.impacted ? (
                      <Badge variant="outline">Impacted</Badge>
                    ) : (
                      <span className="text-sm text-muted-foreground">Normal</span>
                    )}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
        <div className="flex flex-wrap gap-1.5">
          {incident.anomaly_ids.slice(0, 8).map((id) => (
            <Button key={id} variant="secondary" size="xs" nativeButton={false} render={<Link to={link(`/anomalies/${encodeURIComponent(id)}`)} />}>
              {id}
              <ArrowRightIcon data-icon="inline-end" />
            </Button>
          ))}
          {incident.anomaly_ids.length > 8 && <span className="self-center text-xs text-muted-foreground">+{incident.anomaly_ids.length - 8} more anomalies</span>}
        </div>
      </CardContent>
    </Card>
  )
}

export function NetworkPage() {
  const api = useApi()
  const query = useQuery({ queryKey: ["network-incidents"], queryFn: ({ signal }) => api.networkIncidents(signal), refetchInterval: false })
  const d = query.data
  const peak = d ? Math.max(0, ...d.simultaneous.map((s) => s.merchants)) : 0
  return (
    <>
      <PageHeader
        title="Network incidents"
        description="Problems shared by many merchants at the same time (same channel, same hours): handled once, at the source, not merchant by merchant."
      />
      {query.isPending ? (
        <Skeleton className="h-72 w-full" />
      ) : query.isError ? (
        <ErrorState error={query.error} onRetry={() => query.refetch()} />
      ) : (
        d && (
          <>
            <section className="grid grid-cols-2 gap-3 lg:grid-cols-3">
              <StatTile label="Network incidents" value={d.incidents.length} sub="confirmed by the network scan" />
              <StatTile label="Merchants affected" value={d.incidents.reduce((n, i) => n + i.flagged_merchants.length, 0)} sub={`of ${d.merchants_total} monitored`} />
              <StatTile label="Peak simultaneous anomalies" value={peak} sub="merchants flagged on the same day" />
            </section>
            <Card>
              <CardHeader>
                <CardTitle>Merchants flagged per day</CardTitle>
                <CardDescription>Red: network-incident day · amber: public holiday</CardDescription>
              </CardHeader>
              <CardContent>
                <SimultaneousChart data={d} />
              </CardContent>
            </Card>
            {d.incidents.length === 0 ? (
              <p className="flex items-center gap-2 text-sm text-muted-foreground">
                <StoreIcon className="size-4" />
                No network-wide incident detected: every anomaly is merchant-specific.
              </p>
            ) : (
              d.incidents.map((incident) => <IncidentDetail key={incident.incident_id} incident={incident} />)
            )}
          </>
        )
      )}
    </>
  )
}
