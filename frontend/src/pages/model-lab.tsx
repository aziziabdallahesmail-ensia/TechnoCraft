import { useQuery } from "@tanstack/react-query"
import { CpuIcon, InfoIcon, ShieldAlertIcon } from "lucide-react"

import { PageHeader } from "@/components/app-shell"
import { Meter, StatTile } from "@/components/motion"
import { ErrorState } from "@/components/states"
import { Badge } from "@/components/ui/badge"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Skeleton } from "@/components/ui/skeleton"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { useApi } from "@/lib/auth"
import { fmtDateTime, fmtInt, fmtPercent, humanize } from "@/lib/format"
import type { ModelLab } from "@/lib/types"

const n = (v: number | null | undefined, d = 3) => (v == null ? "—" : v.toFixed(d))

function Benchmark({ data }: { data: ModelLab }) {
  const bench = data.selection?.anomaly?.benchmark_test_oof ?? {}
  const selected = data.card.selected_model
  const rows = Object.entries(bench).sort((a, b) => b[1].test_f1 - a[1].test_f1)
  return (
    <div className="overflow-x-auto rounded-lg border">
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead className="pl-4">Model</TableHead>
            <TableHead className="text-right">F1 (training)</TableHead>
            <TableHead className="text-right">F1 (unseen merchants)</TableHead>
            <TableHead className="text-right">PR-AUC</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {rows.map(([name, m]) => (
            <TableRow key={name} className={name === selected ? "bg-primary/5 font-medium" : undefined}>
              <TableCell className="pl-4">
                {humanize(name)}
                {name === selected && (
                  <Badge variant="secondary" className="ml-2">
                    selected
                  </Badge>
                )}
              </TableCell>
              <TableCell className="text-right font-mono tabular-nums">{n(m.train_f1)}</TableCell>
              <TableCell className="text-right font-mono tabular-nums">{n(m.test_f1)}</TableCell>
              <TableCell className="text-right font-mono tabular-nums">{n(m.pr_auc)}</TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  )
}

function Robustness({ data }: { data: ModelLab }) {
  const e = data.evaluation
  if (!e) return null
  const full = e.train_metrics
  const variants = [
    ...Object.entries(e.ablations).map(([k, v]) => ({ name: `Without ${humanize(k.replace(/^no_/, ""))}`, kind: "Ablation", m: v.train })),
    ...Object.entries(e.alternatives).map(([k, v]) => ({ name: v.description || humanize(k), kind: "Alternative", m: v.train })),
  ]
  return (
    <div className="overflow-x-auto rounded-lg border">
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead className="pl-4">Variant</TableHead>
            <TableHead>Kind</TableHead>
            <TableHead className="text-right">F1</TableHead>
            <TableHead className="text-right">Episode precision</TableHead>
            <TableHead className="text-right">False alarms</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          <TableRow className="bg-primary/5 font-medium">
            <TableCell className="pl-4">Full engine (selected)</TableCell>
            <TableCell>Reference</TableCell>
            <TableCell className="text-right font-mono tabular-nums">{n(full.f1)}</TableCell>
            <TableCell className="text-right font-mono tabular-nums">{n(full.episode_precision)}</TableCell>
            <TableCell className="text-right font-mono tabular-nums">{fmtInt(full.fp)}</TableCell>
          </TableRow>
          {variants.map((v) => (
            <TableRow key={v.name}>
              <TableCell className="pl-4 whitespace-normal">{v.name}</TableCell>
              <TableCell>
                <Badge variant="outline">{v.kind}</Badge>
              </TableCell>
              <TableCell className="text-right font-mono tabular-nums">{n(v.m.f1)}</TableCell>
              <TableCell className="text-right font-mono tabular-nums">{n(v.m.episode_precision)}</TableCell>
              <TableCell className="text-right font-mono tabular-nums">{fmtInt(v.m.fp)}</TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  )
}

function ThresholdSweep({ data }: { data: ModelLab }) {
  const e = data.evaluation
  if (!e) return null
  return (
    <div className="overflow-x-auto rounded-lg border">
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead className="pl-4">Opening threshold</TableHead>
            <TableHead className="text-right">Precision</TableHead>
            <TableHead className="text-right">Recall</TableHead>
            <TableHead className="text-right">F1</TableHead>
            <TableHead className="text-right">False alarms</TableHead>
            <TableHead className="text-right">Test days flagged</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {e.threshold_sweep.map((r) => (
            <TableRow key={r.open_threshold} className={r.open_threshold === e.open_threshold ? "bg-primary/5 font-medium" : undefined}>
              <TableCell className="pl-4 font-mono">
                {r.open_threshold}
                {r.open_threshold === e.open_threshold && (
                  <Badge variant="secondary" className="ml-2">
                    learned
                  </Badge>
                )}
              </TableCell>
              <TableCell className="text-right font-mono tabular-nums">{n(r.precision)}</TableCell>
              <TableCell className="text-right font-mono tabular-nums">{n(r.recall)}</TableCell>
              <TableCell className="text-right font-mono tabular-nums">{n(r.f1)}</TableCell>
              <TableCell className="text-right font-mono tabular-nums">{fmtInt(r.fp)}</TableCell>
              <TableCell className="text-right font-mono tabular-nums">{fmtInt(r.test_flagged_days)}</TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  )
}

export function ModelLabPage() {
  const api = useApi()
  const query = useQuery({ queryKey: ["model-lab"], queryFn: ({ signal }) => api.modelLab(signal), refetchInterval: false })
  const d = query.data
  const m = d?.card.held_out_test_metrics ?? {}
  const importance = d?.lab?.detector_importance ?? []
  const maxImp = Math.max(1e-9, ...importance.map((i) => i.mean_contribution))
  const recallByType = Object.entries(d?.evaluation?.recall_by_type ?? {}) as [string, { days: number; detected: number; recall: number }][]
  return (
    <>
      <PageHeader
        title="Model lab"
        description="How the anomaly model was chosen, validated and stress-tested: every figure comes from the engine's stored evaluation files."
      />
      {query.isPending ? (
        <Skeleton className="h-96 w-full" />
      ) : query.isError ? (
        <ErrorState error={query.error} onRetry={() => query.refetch()} />
      ) : (
        d && (
          <>
            <section className="grid grid-cols-2 gap-3 lg:grid-cols-4">
              <StatTile label="Selected model" value={humanize(d.card.selected_model)} sub={d.card.consensus_members.join(" · ")} />
              <StatTile label="F1 · unseen merchants" value={n(m.f1)} sub={`precision ${n(m.precision)} · recall ${n(m.recall)}`} />
              <StatTile label="PR-AUC" value={n(m.pr_auc)} sub={`episode recall ${fmtPercent(m.episode_recall, 0)}`} />
              <StatTile
                label="Prediction file"
                value={d.card.submission ? `${fmtInt(d.card.submission.flagged)} / ${fmtInt(d.card.submission.rows)} flagged` : "—"}
                sub={d.card.submission ? `sha256 ${d.card.submission.sha256.slice(0, 12)}…` : undefined}
              />
            </section>
            <Card>
              <CardContent className="flex flex-wrap items-start gap-2 text-sm text-muted-foreground">
                <InfoIcon className="mt-0.5 size-4 shrink-0" />
                <span>
                  "Unseen merchants" = cross-validation where the model is scored on merchants whose labels it never saw. Only {d.evaluation?.train_metrics.tp ?? "a few"} labelled
                  anomalous days exist, so treat these figures as optimistic. Insights exported {fmtDateTime(d.insights.built_at)} ({d.insights.source ?? "unknown source"}).
                </span>
              </CardContent>
            </Card>
            <Tabs defaultValue="benchmark">
              <TabsList className="flex-wrap">
                <TabsTrigger value="benchmark">Benchmark</TabsTrigger>
                <TabsTrigger value="drivers">What drives decisions</TabsTrigger>
                <TabsTrigger value="robustness">Robustness</TabsTrigger>
                <TabsTrigger value="threshold">Threshold</TabsTrigger>
                <TabsTrigger value="data">Data cleaning</TabsTrigger>
              </TabsList>
              <TabsContent value="benchmark" className="mt-4">
                <Card>
                  <CardHeader>
                    <CardTitle>Anomaly models compared</CardTitle>
                    <CardDescription>Same validation protocol for every model; selected by {d.card.selected_by ?? "the benchmark notebook"}</CardDescription>
                  </CardHeader>
                  <CardContent>
                    <Benchmark data={d} />
                  </CardContent>
                </Card>
              </TabsContent>
              <TabsContent value="drivers" className="mt-4 grid grid-cols-1 gap-4 xl:grid-cols-2">
                <Card>
                  <CardHeader>
                    <CardTitle>Detector importance</CardTitle>
                    <CardDescription>Average Shapley contribution to the score of flagged days (points out of 100)</CardDescription>
                  </CardHeader>
                  <CardContent className="flex flex-col gap-3">
                    {importance.map((imp, i) => (
                      <div key={imp.detector} className="grid grid-cols-[minmax(8rem,16rem)_1fr_4rem] items-center gap-3 text-sm">
                        <span className="truncate" title={imp.label}>
                          {imp.label}
                        </span>
                        <Meter value={imp.mean_contribution / maxImp} index={i} />
                        <span className="text-right font-mono tabular-nums">{imp.mean_contribution.toFixed(1)}</span>
                      </div>
                    ))}
                  </CardContent>
                </Card>
                <Card>
                  <CardHeader>
                    <CardTitle>Recall by anomaly type</CardTitle>
                    <CardDescription>Labelled training days the engine found, per official type</CardDescription>
                  </CardHeader>
                  <CardContent className="flex flex-col gap-3">
                    {recallByType.map(([type, r], i) => (
                      <div key={type} className="grid grid-cols-[minmax(8rem,12rem)_1fr_5rem] items-center gap-3 text-sm">
                        <span>{humanize(type)}</span>
                        <Meter value={r.recall} index={i} color="var(--status-good)" />
                        <span className="text-right font-mono tabular-nums">
                          {r.detected}/{r.days}
                        </span>
                      </div>
                    ))}
                  </CardContent>
                </Card>
              </TabsContent>
              <TabsContent value="robustness" className="mt-4 flex flex-col gap-4">
                <Card>
                  <CardHeader>
                    <CardTitle>Ablations and alternatives</CardTitle>
                    <CardDescription>What happens when a component is removed, or a simpler method is used instead</CardDescription>
                  </CardHeader>
                  <CardContent>
                    <Robustness data={d} />
                  </CardContent>
                </Card>
                {d.evaluation?.blind_spots?.length ? (
                  <Card>
                    <CardHeader>
                      <CardTitle className="flex items-center gap-2">
                        <ShieldAlertIcon className="size-4" />
                        Known limits
                      </CardTitle>
                      <CardDescription>Stated by the engine's own evaluation</CardDescription>
                    </CardHeader>
                    <CardContent>
                      <ul className="flex list-disc flex-col gap-1.5 pl-5 text-sm">
                        {d.evaluation.blind_spots.map((b) => (
                          <li key={b}>{b}</li>
                        ))}
                      </ul>
                    </CardContent>
                  </Card>
                ) : null}
              </TabsContent>
              <TabsContent value="threshold" className="mt-4">
                <Card>
                  <CardHeader>
                    <CardTitle>Operating point</CardTitle>
                    <CardDescription>
                      Opening threshold learned on training labels: {d.evaluation?.open_threshold ?? "—"} (episode continuation from {d.lab?.thresholds.extend ?? "—"}, deep-consensus
                      path from {d.evaluation?.hybrid_threshold ?? "—"})
                    </CardDescription>
                  </CardHeader>
                  <CardContent>
                    <ThresholdSweep data={d} />
                  </CardContent>
                </Card>
              </TabsContent>
              <TabsContent value="data" className="mt-4 flex flex-col gap-4">
                {(d.cleaning ?? []).map((c) => (
                  <Card key={c.source}>
                    <CardHeader>
                      <CardTitle className="flex items-center gap-2">
                        <CpuIcon className="size-4" />
                        {humanize(c.source)} data · {fmtInt(c.rows_raw)} rows → {fmtInt(c.rows_clean)} kept
                      </CardTitle>
                    </CardHeader>
                    <CardContent>
                      <div className="overflow-x-auto rounded-lg border">
                        <Table>
                          <TableHeader>
                            <TableRow>
                              <TableHead className="pl-4">Check</TableHead>
                              <TableHead className="text-right">Rows</TableHead>
                              <TableHead>Action</TableHead>
                              <TableHead>Why</TableHead>
                            </TableRow>
                          </TableHeader>
                          <TableBody>
                            {c.steps.map((s) => (
                              <TableRow key={s.step}>
                                <TableCell className="pl-4">{humanize(s.step)}</TableCell>
                                <TableCell className="text-right font-mono tabular-nums">{fmtInt(s.rows_affected)}</TableCell>
                                <TableCell className="whitespace-normal">{s.action}</TableCell>
                                <TableCell className="text-sm whitespace-normal text-muted-foreground">{s.why}</TableCell>
                              </TableRow>
                            ))}
                          </TableBody>
                        </Table>
                      </div>
                    </CardContent>
                  </Card>
                ))}
              </TabsContent>
            </Tabs>
          </>
        )
      )}
    </>
  )
}
