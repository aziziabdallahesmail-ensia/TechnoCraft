import { useQuery } from "@tanstack/react-query"
import { format, parseISO } from "date-fns"
import { ActivityIcon, CpuIcon } from "lucide-react"
import { Link } from "react-router"
import { Area, CartesianGrid, ComposedChart, Line, ReferenceLine, XAxis, YAxis } from "recharts"

import { PageHeader } from "@/components/app-shell"
import { prefersReducedMotion, StatTile } from "@/components/motion"
import { ErrorState } from "@/components/states"
import { Badge } from "@/components/ui/badge"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { ChartContainer, ChartTooltip, ChartTooltipContent, type ChartConfig } from "@/components/ui/chart"
import { Empty, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from "@/components/ui/empty"
import { Select, SelectContent, SelectGroup, SelectItem, SelectLabel, SelectSeparator, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Skeleton } from "@/components/ui/skeleton"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group"
import { ApiError } from "@/lib/api"
import { useApi } from "@/lib/auth"
import { useUrlState } from "@/lib/filters"
import { fmtAmount, fmtCompact, fmtDate, fmtInt, fmtPercent } from "@/lib/format"
import type { ActivityFilters, ForecastData, ForecastTarget } from "@/lib/types"

const NETWORK = "__network__"
const ALERT_LABEL: Record<string, string> = {
  EXPECTED_DROP: "Expected drop",
  CAPACITY_PEAK: "Capacity peak",
}

function metric(data: ForecastData, key: string): number | null {
  const v = data.metrics?.[key]
  return typeof v === "number" ? v : null
}

function ForecastChart({ data }: { data: ForecastData }) {
  const fmt = data.target === "amt_acc" ? fmtAmount : fmtInt
  const rows = [
    ...data.history.map((h) => ({ date: h.date, actual: h.actual, p50: null as number | null, band: null as [number, number] | null })),
    ...data.forecast.map((f) => ({ date: f.date, actual: null as number | null, p50: f.p50, band: [f.p10, f.p90] as [number, number] })),
  ]
  const config = {
    actual: { label: "Actual", color: "var(--chart-1)" },
    p50: { label: "Forecast (most likely)", color: "var(--status-serious)" },
    band: { label: "80% range", color: "var(--status-serious)" },
  } satisfies ChartConfig
  return (
    <ChartContainer config={config} className="aspect-auto h-72 w-full">
      <ComposedChart data={rows} margin={{ left: 4, right: 12, top: 8 }} accessibilityLayer>
        <CartesianGrid vertical={false} />
        <XAxis dataKey="date" tickLine={false} axisLine={false} tickMargin={8} minTickGap={24} tickFormatter={(v: string) => format(parseISO(v), "d MMM")} />
        <YAxis tickLine={false} axisLine={false} width={52} tickFormatter={(v: number) => fmtCompact(v)} />
        {data.origin && <ReferenceLine x={data.origin} stroke="var(--muted-foreground)" strokeDasharray="4 4" />}
        <ChartTooltip
          content={
            <ChartTooltipContent
              labelFormatter={(_, payload) => {
                const d = payload?.[0]?.payload?.date as string | undefined
                return d ? format(parseISO(d), "EEE d MMM yyyy") : ""
              }}
              formatter={(value, name) => {
                const label = name === "band" ? "80% range" : name === "p50" ? "Forecast" : "Actual"
                const text = Array.isArray(value) ? `${fmt(value[0] as number)} – ${fmt(value[1] as number)}` : fmt(value as number)
                return (
                  <div className="flex w-full justify-between gap-4">
                    <span className="text-muted-foreground">{label}</span>
                    <span className="font-mono font-medium tabular-nums">{text}</span>
                  </div>
                )
              }}
            />
          }
        />
        <Area dataKey="band" stroke="none" fill="var(--color-band)" fillOpacity={0.18} isAnimationActive={!prefersReducedMotion()} connectNulls={false} />
        <Line dataKey="actual" stroke="var(--color-actual)" strokeWidth={2.5} dot={false} connectNulls={false} isAnimationActive={!prefersReducedMotion()} />
        <Line dataKey="p50" stroke="var(--color-p50)" strokeWidth={2.5} strokeDasharray="6 4" dot={{ r: 3 }} connectNulls={false} isAnimationActive={!prefersReducedMotion()} />
      </ComposedChart>
    </ChartContainer>
  )
}

function Unavailable({ message }: { message: string }) {
  return (
    <Empty className="border border-dashed" role="status">
      <EmptyHeader>
        <EmptyMedia variant="icon">
          <CpuIcon />
        </EmptyMedia>
        <EmptyTitle>Forecasts have not been produced yet</EmptyTitle>
        <EmptyDescription>
          The 7-day forecast is computed by a full run of the AI engine, which needs its machine-learning packages (PyTorch, LightGBM). Run it once on the host,
          then rebuild the backend so it serves the result.
        </EmptyDescription>
        <EmptyDescription className="font-mono text-xs break-words">{message}</EmptyDescription>
      </EmptyHeader>
    </Empty>
  )
}

export function ForecastPage() {
  const api = useApi()
  const [target, setTarget] = useUrlState<ForecastTarget>("target", "n_tx")
  const [merchant, setMerchant] = useUrlState<string>("merchant", "")
  const options = useQuery({
    queryKey: ["filters", "forecast"],
    queryFn: ({ signal }) => api.filterOptions({} as ActivityFilters, signal),
    refetchInterval: false,
  })
  const query = useQuery({
    queryKey: ["forecast", target, merchant],
    queryFn: ({ signal }) => api.forecast(target, merchant || null, signal),
    retry: false,
    refetchInterval: false,
  })
  const d = query.data
  const unavailable = query.error instanceof ApiError && query.error.code === "insight_unavailable"
  const merchants = options.data?.merchant_ids ?? []
  const items = [{ value: NETWORK, label: "Whole network" }, ...merchants.map((m) => ({ value: m, label: m }))]
  const fmt = target === "amt_acc" ? (v: number | null) => `${fmtAmount(v)} DZD` : fmtInt
  const total = d ? d.forecast.reduce((s, f) => s + f.p50, 0) : null
  const drivers = d?.forecast.find((f) => f.drivers?.length)?.drivers ?? null
  return (
    <>
      <PageHeader
        title="Forecast · next 7 days"
        description="Expected normal activity with an 80% range, so a day outside the range can be spotted early. Trained on normal days only."
        actions={
          <>
            <ToggleGroup variant="outline" size="sm" spacing={0} value={[target]} onValueChange={(v) => v[0] && setTarget(v[0] as ForecastTarget)} aria-label="Measure">
              <ToggleGroupItem value="n_tx">Transactions</ToggleGroupItem>
              <ToggleGroupItem value="amt_acc">Accepted value</ToggleGroupItem>
            </ToggleGroup>
            <Select items={items} value={merchant || NETWORK} onValueChange={(next) => setMerchant(!next || next === NETWORK ? null : String(next))}>
              <SelectTrigger aria-label="Scope" className="h-9 min-w-44 rounded-lg bg-card">
                <SelectValue />
              </SelectTrigger>
              <SelectContent alignItemWithTrigger={false} align="end">
                <SelectGroup>
                  <SelectLabel>Scope</SelectLabel>
                  <SelectItem value={NETWORK}>Whole network</SelectItem>
                </SelectGroup>
                <SelectSeparator />
                <SelectGroup>
                  {merchants.map((m) => (
                    <SelectItem key={m} value={m}>
                      {m}
                    </SelectItem>
                  ))}
                </SelectGroup>
              </SelectContent>
            </Select>
          </>
        }
      />
      {query.isPending ? (
        <Skeleton className="h-80 w-full" />
      ) : unavailable ? (
        <Unavailable message={(query.error as ApiError).message} />
      ) : query.isError ? (
        <ErrorState error={query.error} onRetry={() => query.refetch()} />
      ) : (
        d && (
          <>
            <section className="grid grid-cols-2 gap-3 lg:grid-cols-4">
              <StatTile label="Expected over 7 days" value={fmt(total)} sub={d.forecast.length ? `${fmtDate(d.forecast[0].date)} – ${fmtDate(d.forecast[d.forecast.length - 1].date)}` : undefined} />
              <StatTile label="Error (WAPE, test period)" value={fmtPercent(metric(d, "wape_model"))} sub={`simple baseline ${fmtPercent(metric(d, "wape_seasonal_naive"))}`} />
              <StatTile label="80% range coverage" value={fmtPercent(metric(d, "coverage80_calibrated"))} sub="real days inside the range (target 80%)" />
              <StatTile label="Model" value={d.members?.join(" + ") ?? "—"} sub={`trained up to ${fmtDate(d.origin)}`} />
            </section>
            <Card>
              <CardHeader>
                <CardTitle className="flex items-center gap-2">
                  <ActivityIcon className="size-4" />
                  {d.merchant_id ?? "Whole network"} · {d.target_label}
                </CardTitle>
                <CardDescription>Last 4 weeks of actual activity, then the forecast with its 80% range (dashed line: forecast start)</CardDescription>
              </CardHeader>
              <CardContent>
                <ForecastChart data={d} />
              </CardContent>
            </Card>
            <section className="grid grid-cols-1 gap-4 xl:grid-cols-2">
              <Card>
                <CardHeader>
                  <CardTitle>{drivers ? `Why this forecast (${fmtDate(d.forecast[0]?.date)})` : "What drives the forecasts"}</CardTitle>
                  <CardDescription>{drivers ? "TreeSHAP of the forecast's explainer: effect of each input on the first forecast day" : "Average TreeSHAP importance over all merchants"}</CardDescription>
                </CardHeader>
                <CardContent className="flex flex-col gap-2.5">
                  {(drivers ?? []).slice(0, 8).map((x) => (
                    <div key={x.feature} className="flex items-center justify-between gap-3 text-sm">
                      <span>{x.label}</span>
                      <span className="font-mono tabular-nums" style={{ color: x.effect_pct >= 0 ? "var(--status-good)" : "var(--status-serious)" }}>
                        {x.effect_pct >= 0 ? "+" : ""}
                        {x.effect_pct.toFixed(1)}%
                      </span>
                    </div>
                  ))}
                  {!drivers &&
                    (d.importance ?? []).slice(0, 8).map((x) => (
                      <div key={x.feature} className="grid grid-cols-[1fr_auto] items-center gap-3 text-sm">
                        <span>{x.label}</span>
                        <span className="font-mono text-muted-foreground tabular-nums">{x.mean_abs.toFixed(3)}</span>
                      </div>
                    ))}
                </CardContent>
              </Card>
              <Card>
                <CardHeader>
                  <CardTitle>Look-ahead alerts</CardTitle>
                  <CardDescription>Merchants whose forecast drops well below, or peaks well above, their usual level</CardDescription>
                </CardHeader>
                <CardContent>
                  {target !== "n_tx" ? (
                    <p className="text-sm text-muted-foreground">Alerts are computed on the number of transactions.</p>
                  ) : d.alerts.length === 0 ? (
                    <p className="text-sm text-muted-foreground">No alert for the next 7 days.</p>
                  ) : (
                    <div className="overflow-x-auto rounded-lg border">
                      <Table>
                        <TableHeader>
                          <TableRow>
                            <TableHead className="pl-4">Merchant</TableHead>
                            <TableHead>Day</TableHead>
                            <TableHead>Alert</TableHead>
                            <TableHead className="text-right">Forecast</TableHead>
                            <TableHead className="text-right">Usual</TableHead>
                          </TableRow>
                        </TableHeader>
                        <TableBody>
                          {d.alerts.map((a) => (
                            <TableRow key={`${a.merchant_id}-${a.date}`}>
                              <TableCell className="pl-4">
                                <Link className="font-medium hover:underline" to={`/forecast?merchant=${encodeURIComponent(a.merchant_id)}${target !== "n_tx" ? `&target=${target}` : ""}`}>
                                  {a.merchant_id}
                                </Link>
                              </TableCell>
                              <TableCell>{fmtDate(a.date)}</TableCell>
                              <TableCell>
                                <Badge variant="outline">{ALERT_LABEL[a.alert] ?? a.alert}</Badge>
                              </TableCell>
                              <TableCell className="text-right font-mono tabular-nums">{fmtInt(a.p50)}</TableCell>
                              <TableCell className="text-right font-mono tabular-nums">{fmtInt(a.level)}</TableCell>
                            </TableRow>
                          ))}
                        </TableBody>
                      </Table>
                    </div>
                  )}
                </CardContent>
              </Card>
            </section>
          </>
        )
      )}
    </>
  )
}
