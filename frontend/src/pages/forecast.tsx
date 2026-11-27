import * as React from "react"
import { useQuery } from "@tanstack/react-query"
import { format, parseISO } from "date-fns"
import { ActivityIcon, BrainCircuitIcon, CpuIcon, CrosshairIcon, GaugeIcon, SparklesIcon, TrophyIcon } from "lucide-react"
import { Link } from "react-router"

import { PageHeader } from "@/components/app-shell"
import {
  BacktestChart,
  candidateLabel,
  CoverageChart,
  DriversChart,
  ENSEMBLE_COLOR,
  FanChart,
  HorizonErrorChart,
  ImportanceChart,
  LeaderboardChart,
  LegendChip,
  MEMBER_META,
  MembersChart,
  memberLabel,
} from "@/components/forecast-charts"
import { CountUp, GlowCard, StatTile } from "@/components/motion"
import { ErrorState } from "@/components/states"
import { Badge } from "@/components/ui/badge"
import { CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Empty, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from "@/components/ui/empty"
import { Select, SelectContent, SelectGroup, SelectItem, SelectLabel, SelectSeparator, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Skeleton } from "@/components/ui/skeleton"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group"
import { ApiError } from "@/lib/api"
import { useApi } from "@/lib/auth"
import { useUrlState } from "@/lib/filters"
import { fmtAmount, fmtDate, fmtInt, fmtPercent } from "@/lib/format"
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

function Unavailable({ message }: { message: string }) {
  return (
    <Empty className="border border-dashed" role="status">
      <EmptyHeader>
        <EmptyMedia variant="icon">
          <CpuIcon />
        </EmptyMedia>
        <EmptyTitle>Forecasts have not been produced yet</EmptyTitle>
        <EmptyDescription>
          The 7-day forecast is computed by the AI engine with the model selected in the benchmark (it needs the machine-learning packages). Run it once on the host,
          then rebuild the backend so it serves the result.
        </EmptyDescription>
        <EmptyDescription className="font-mono text-xs break-words">{message}</EmptyDescription>
      </EmptyHeader>
    </Empty>
  )
}

function SectionTitle({ icon: Icon, children }: { icon: React.ComponentType<{ className?: string }>; children: React.ReactNode }) {
  return (
    <CardTitle className="flex items-center gap-2">
      <Icon className="size-4 text-muted-foreground" />
      {children}
    </CardTitle>
  )
}

/** Hero: which model is served, why it was chosen, and how it is built. */
function ModelHero({ data }: { data: ForecastData }) {
  const sel = data.selection
  const members = data.members ?? []
  const chosen = sel?.leaderboard.find((c) => c.selected)
  const total = sel?.leaderboard.length ?? 0
  const naive = sel?.leaderboard.find((c) => c.name === "seasonal_naive")
  return (
    <GlowCard index={0} className="overflow-hidden">
      <CardContent className="grid gap-6 lg:grid-cols-[1.1fr_1fr]">
        <div className="flex flex-col gap-3">
          <div className="flex flex-wrap items-center gap-2">
            <Badge variant="outline" className="gap-1">
              <TrophyIcon className="size-3" />
              {chosen ? `Ranked #${chosen.rank} of ${total} candidates` : "Selected model"}
            </Badge>
            <Badge variant="outline">Served forecaster</Badge>
          </div>
          <h2 className="text-2xl font-bold tracking-tight">
            <span style={{ color: ENSEMBLE_COLOR }}>●</span> {members.map(memberLabel).join(" + ")} <span className="text-muted-foreground">ensemble</span>
          </h2>
          <p className="max-w-prose text-sm text-muted-foreground">
            The forecast is the average of these members, each trained only on information available on the forecast day and only on normal days, so a gap
            between forecast and reality points to unusual activity. The 80% range is calibrated on past forecasts (split-conformal), so about 8 days in 10 fall inside it.
          </p>
          {sel?.rule && (
            <p className="text-xs text-muted-foreground">
              <span className="font-semibold text-foreground">Selection rule:</span> {sel.rule}
              {sel.selected_by && <> · {sel.selected_by}</>}
            </p>
          )}
          {chosen?.skill != null && naive?.skill != null && (
            <p className="text-xs text-muted-foreground">
              Its error is <span className="font-semibold text-foreground">{Math.round((1 - chosen.skill / naive.skill) * 100)}% lower</span> than the "same weekday last week"
              baseline in training cross-validation.
            </p>
          )}
          {sel?.attribution && <p className="text-[0.7rem] text-muted-foreground">{sel.attribution}</p>}
        </div>
        <div className="grid content-start gap-3 sm:grid-cols-2">
          {members.map((m) => (
            <div key={m} className="flex flex-col gap-1.5 rounded-xl bg-tile p-3.5">
              <span className="flex items-center gap-2 text-sm font-semibold">
                <span className="w-4 border-t-2 border-dashed" style={{ borderColor: MEMBER_META[m]?.color }} />
                {MEMBER_META[m]?.label ?? m}
              </span>
              <span className="text-xs text-muted-foreground">{MEMBER_META[m]?.kind}</span>
              {typeof (data.metrics?.members_test_wape as Record<string, number> | undefined)?.[m] === "number" && (
                <span className="text-xs">
                  Test-period error{" "}
                  <span className="font-mono font-semibold tabular-nums">{fmtPercent((data.metrics!.members_test_wape as Record<string, number>)[m])}</span>
                </span>
              )}
            </div>
          ))}
          <div className="flex flex-col gap-1.5 rounded-xl p-3.5 ring-1 ring-border sm:col-span-2">
            <span className="flex items-center gap-2 text-sm font-semibold">
              <SparklesIcon className="size-3.5" />
              Explained with LightGBM + TreeSHAP
            </span>
            <span className="text-xs text-muted-foreground">A quantile LightGBM model is trained alongside on the same features; its exact SHAP values explain what drives each forecast day.</span>
          </div>
        </div>
      </CardContent>
    </GlowCard>
  )
}

export function ForecastPage() {
  const api = useApi()
  const [target, setTarget] = useUrlState<ForecastTarget>("target", "n_tx")
  const [merchant, setMerchant] = useUrlState<string>("merchant", "")
  const [showMembers, setShowMembers] = React.useState<Record<string, boolean>>({ transformer: true, timestral_zero_shot: true })
  const [showNaive, setShowNaive] = React.useState(true)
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
  const lastWeek = d ? d.history.slice(-7).reduce((s, h) => s + (h.actual ?? 0), 0) : null
  const change = total !== null && lastWeek ? total / lastWeek - 1 : null
  const drivers = d?.forecast.find((f) => f.drivers?.length)?.drivers ?? null
  const members = (d?.members ?? []).filter((m) => MEMBER_META[m])
  const memberWape = (d?.metrics?.members_test_wape as Record<string, number> | undefined) ?? {}
  const memberRows = d
    ? [
        { key: "ensemble", label: "Ensemble (served)", wape: metric(d, "wape_model") ?? 0, color: ENSEMBLE_COLOR, note: "Average of the selected members, calibrated 80% range." },
        ...Object.entries(memberWape)
          .filter(([k]) => MEMBER_META[k])
          .map(([k, v]) => ({ key: k, label: MEMBER_META[k].short + (k === "lightgbm_quantile" ? " (explainer)" : ""), wape: v, color: MEMBER_META[k].color, note: MEMBER_META[k].kind })),
        { key: "naive", label: "Seasonal naive", wape: metric(d, "wape_seasonal_naive") ?? 0, color: "var(--muted-foreground)", note: "Same weekday last week: the baseline every model must beat." },
      ]
    : []
  const toggleMember = (m: string) => setShowMembers((s) => ({ ...s, [m]: !s[m] }))
  const scopeLabel = d?.merchant_id ?? "Whole network"
  return (
    <>
      <PageHeader
        title="Forecast · next 7 days"
        description="Expected normal activity from the benchmark-selected ensemble, with a calibrated 80% range, its out-of-sample track record and what drives it."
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
        <div className="flex flex-col gap-4">
          <Skeleton className="h-48 w-full" />
          <Skeleton className="h-96 w-full" />
        </div>
      ) : unavailable ? (
        <Unavailable message={(query.error as ApiError).message} />
      ) : query.isError ? (
        <ErrorState error={query.error} onRetry={() => query.refetch()} />
      ) : (
        d && (
          <>
            <ModelHero data={d} />

            <section className="grid grid-cols-2 gap-3 lg:grid-cols-4">
              <StatTile
                label="Expected over 7 days"
                value={<CountUp value={total} format={fmt} />}
                sub={change !== null ? `${change >= 0 ? "+" : ""}${(change * 100).toFixed(1)}% vs last 7 days` : undefined}
              />
              <StatTile
                label="Error (WAPE, test period)"
                value={<CountUp value={metric(d, "wape_model")} format={(v) => fmtPercent(v)} />}
                sub={`all merchants · ${Math.round((metric(d, "improvement_vs_naive") ?? 0) * 100)}% better than seasonal naive (${fmtPercent(metric(d, "wape_seasonal_naive"))})`}
              />
              {d.scope_metrics ? (
                <StatTile
                  label={`Error for ${d.merchant_id}`}
                  value={<CountUp value={d.scope_metrics.wape_model} format={(v) => fmtPercent(v)} />}
                  sub={`its test days · naive ${fmtPercent(d.scope_metrics.wape_naive)} · ${fmtPercent(d.scope_metrics.coverage80)} inside range`}
                />
              ) : (
                <StatTile
                  label="Network-level error"
                  value={<CountUp value={metric(d, "network_wape_model")} format={(v) => fmtPercent(v)} />}
                  sub={`daily network totals · naive ${fmtPercent(metric(d, "network_wape_naive"))}`}
                />
              )}
              <StatTile
                label="80% range coverage"
                value={<CountUp value={metric(d, "coverage80_calibrated")} format={(v) => fmtPercent(v)} />}
                sub="real test days inside the range (target 80%)"
              />
            </section>

            <GlowCard index={1}>
              <CardHeader>
                <SectionTitle icon={ActivityIcon}>
                  {scopeLabel} · {d.target_label}
                </SectionTitle>
                <CardDescription>
                  Last 4 weeks of actual activity, then the ensemble forecast from {fmtDate(d.origin)} with its 80% range. Dotted lines: what each member forecasts on its own.
                </CardDescription>
              </CardHeader>
              <CardContent className="flex flex-col gap-3">
                <div className="flex flex-wrap items-center gap-2">
                  <LegendChip color="var(--foreground)" label="Actual" />
                  <LegendChip color={ENSEMBLE_COLOR} label="Ensemble forecast" />
                  <LegendChip color={ENSEMBLE_COLOR} label="80% range" shape="band" />
                  {d.merchant_id && <LegendChip color="var(--status-critical)" label="Flagged anomaly day" shape="dot" />}
                  <span className="mx-1 h-4 w-px bg-border" />
                  {members.map((m) => (
                    <LegendChip key={m} color={MEMBER_META[m].color} label={MEMBER_META[m].short} dashed active={showMembers[m]} onClick={() => toggleMember(m)} />
                  ))}
                </div>
                <FanChart data={d} showMembers={showMembers} />
              </CardContent>
            </GlowCard>

            <GlowCard index={2}>
              <CardHeader>
                <SectionTitle icon={CrosshairIcon}>Track record · forecast vs reality on unseen days</SectionTitle>
                <CardDescription>
                  Each week of the test period ({fmtDate(d.metrics?.date_from as string | undefined)} – {fmtDate(d.metrics?.date_to as string | undefined)}) was forecast using
                  only the data available before it. Red dots: days that fell outside the 80% range.
                </CardDescription>
              </CardHeader>
              <CardContent className="flex flex-col gap-3">
                {d.backtest.length ? (
                  <>
                    <div className="flex flex-wrap items-center gap-2">
                      <LegendChip color="var(--foreground)" label="Actual" />
                      <LegendChip color={ENSEMBLE_COLOR} label="Ensemble forecast" />
                      <LegendChip color={ENSEMBLE_COLOR} label="80% range" shape="band" />
                      <LegendChip color="var(--status-critical)" label="Outside the range" shape="dot" />
                      <span className="mx-1 h-4 w-px bg-border" />
                      <LegendChip color="var(--muted-foreground)" label="Seasonal naive" dashed active={showNaive} onClick={() => setShowNaive((v) => !v)} />
                      {members.map((m) => (
                        <LegendChip key={m} color={MEMBER_META[m].color} label={MEMBER_META[m].short} dashed active={showMembers[m]} onClick={() => toggleMember(m)} />
                      ))}
                    </div>
                    <BacktestChart data={d} showMembers={showMembers} showNaive={showNaive} />
                  </>
                ) : (
                  <p className="text-sm text-muted-foreground">No test-period forecast for this scope.</p>
                )}
              </CardContent>
            </GlowCard>

            <section className="grid grid-cols-1 gap-4 xl:grid-cols-2">
              <GlowCard index={3}>
                <CardHeader>
                  <SectionTitle icon={TrophyIcon}>Why this model · benchmark leaderboard</SectionTitle>
                  <CardDescription>
                    Skill = error ÷ seasonal-naive error over 16 rolling origins (lower is better; dashed line = no better than the baseline). Hover a bar for its test-period and
                    unseen-merchant error.
                  </CardDescription>
                </CardHeader>
                <CardContent>{d.selection ? <LeaderboardChart items={d.selection.leaderboard} /> : <p className="text-sm text-muted-foreground">No benchmark record found.</p>}</CardContent>
              </GlowCard>
              <GlowCard index={4}>
                <CardHeader>
                  <SectionTitle icon={BrainCircuitIcon}>Ensemble vs its members · test period</SectionTitle>
                  <CardDescription>
                    Error of each member on its own over the same unseen days, recomputed in this run. Averaging a trained network with a zero-shot foundation model keeps the error
                    low and steadier across periods.
                  </CardDescription>
                </CardHeader>
                <CardContent className="flex flex-col gap-3">
                  <MembersChart rows={memberRows} />
                  {d.selection && (
                    <p className="text-xs text-muted-foreground">
                      Benchmark winner by rule: <span className="font-medium text-foreground">{candidateLabel(d.selection.members.join(" + "))}</span>. Best single model on this
                      run's test weeks:{" "}
                      <span className="font-medium text-foreground">
                        {memberRows
                          .filter((r) => r.key !== "ensemble" && r.key !== "naive")
                          .sort((a, b) => a.wape - b.wape)
                          .map((r) => `${r.label} (${fmtPercent(r.wape)})`)[0] ?? "—"}
                      </span>
                      .
                    </p>
                  )}
                </CardContent>
              </GlowCard>
            </section>

            <section className="grid grid-cols-1 gap-4 xl:grid-cols-2">
              <GlowCard index={5}>
                <CardHeader>
                  <SectionTitle icon={GaugeIcon}>Error by days ahead</SectionTitle>
                  <CardDescription>Test-period WAPE for each forecast horizon, all merchants: the ensemble stays well below the baseline all week.</CardDescription>
                </CardHeader>
                <CardContent className="flex flex-col gap-3">
                  <div className="flex flex-wrap gap-2">
                    <LegendChip color={ENSEMBLE_COLOR} label="Ensemble" />
                    <LegendChip color="var(--muted-foreground)" label="Seasonal naive" dashed />
                  </div>
                  <HorizonErrorChart items={d.horizon} />
                </CardContent>
              </GlowCard>
              <GlowCard index={6}>
                <CardHeader>
                  <SectionTitle icon={CrosshairIcon}>Is the 80% range honest?</SectionTitle>
                  <CardDescription>Share of real test days (all merchants) that fell inside the calibrated range, per horizon. Bars near the dashed 80% target mean the range can be trusted.</CardDescription>
                </CardHeader>
                <CardContent>
                  <CoverageChart items={d.horizon} />
                </CardContent>
              </GlowCard>
            </section>

            <section className="grid grid-cols-1 gap-4 xl:grid-cols-2">
              <GlowCard index={7}>
                <CardHeader>
                  <SectionTitle icon={SparklesIcon}>{drivers ? `Why this forecast · ${fmtDate(d.forecast[0]?.date)}` : "What drives the forecasts"}</SectionTitle>
                  <CardDescription>
                    {drivers
                      ? "TreeSHAP of the explainer model: how much each input pushes the first forecast day up or down versus the merchant's usual level."
                      : "Average TreeSHAP importance of each input over all merchants. Pick a merchant to see signed drivers of its forecast."}
                  </CardDescription>
                </CardHeader>
                <CardContent>
                  {drivers ? (
                    <DriversChart
                      items={drivers.slice(0, 8).map((x) => ({
                        label: x.label,
                        effect: x.effect_pct,
                        value: x.value === null || x.value === undefined ? "—" : typeof x.value === "number" ? String(Math.round(x.value * 100) / 100) : String(x.value),
                      }))}
                    />
                  ) : (
                    <ImportanceChart items={(d.importance ?? []).slice(0, 8)} />
                  )}
                </CardContent>
              </GlowCard>
              <GlowCard index={8}>
                <CardHeader>
                  <SectionTitle icon={ActivityIcon}>Look-ahead alerts</SectionTitle>
                  <CardDescription>Merchants whose forecast drops well below, or peaks well above, their usual level</CardDescription>
                </CardHeader>
                <CardContent>
                  {target !== "n_tx" ? (
                    <p className="text-sm text-muted-foreground">Alerts are computed on the number of transactions.</p>
                  ) : d.alerts.length === 0 ? (
                    <p className="text-sm text-muted-foreground">No alert for the next 7 days.</p>
                  ) : (
                    <div className="max-h-80 overflow-auto rounded-lg border">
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
                                <Link className="font-medium hover:underline" to={`/forecast?merchant=${encodeURIComponent(a.merchant_id)}`}>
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
              </GlowCard>
            </section>

            <GlowCard index={9}>
              <CardHeader>
                <SectionTitle icon={ActivityIcon}>The 7 days in numbers</SectionTitle>
                <CardDescription>Table view of the forecast: the ensemble's range and each member's own forecast</CardDescription>
              </CardHeader>
              <CardContent>
                <div className="overflow-x-auto rounded-lg border">
                  <Table>
                    <TableHeader>
                      <TableRow>
                        <TableHead className="pl-4">Day</TableHead>
                        <TableHead className="text-right">Low (P10)</TableHead>
                        <TableHead className="text-right">Most likely</TableHead>
                        <TableHead className="text-right">High (P90)</TableHead>
                        {members.map((m) => (
                          <TableHead key={m} className="text-right">
                            {MEMBER_META[m].short}
                          </TableHead>
                        ))}
                        {d.merchant_id && <TableHead>Alert</TableHead>}
                      </TableRow>
                    </TableHeader>
                    <TableBody>
                      {d.forecast.map((f) => (
                        <TableRow key={f.date}>
                          <TableCell className="pl-4">{format(parseISO(f.date), "EEE d MMM")}</TableCell>
                          <TableCell className="text-right font-mono text-muted-foreground tabular-nums">{fmt(f.p10)}</TableCell>
                          <TableCell className="text-right font-mono font-semibold tabular-nums">{fmt(f.p50)}</TableCell>
                          <TableCell className="text-right font-mono text-muted-foreground tabular-nums">{fmt(f.p90)}</TableCell>
                          {members.map((m) => (
                            <TableCell key={m} className="text-right font-mono tabular-nums">
                              {fmt(f.members?.[m] ?? null)}
                            </TableCell>
                          ))}
                          {d.merchant_id && <TableCell>{f.alert ? <Badge variant="outline">{ALERT_LABEL[f.alert] ?? f.alert}</Badge> : "—"}</TableCell>}
                        </TableRow>
                      ))}
                    </TableBody>
                  </Table>
                </div>
              </CardContent>
            </GlowCard>
          </>
        )
      )}
    </>
  )
}
