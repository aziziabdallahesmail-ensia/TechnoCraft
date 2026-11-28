import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { useState } from "react"
import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts"
import {
  ActivityIcon,
  CirclePauseIcon,
  PlayIcon,
  RadioIcon,
} from "lucide-react"

import { Button } from "@/components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import type { Anomaly, AnomalyExplanation, AnomalyList } from "@/lib/types"

type Row = Record<string, unknown>
interface Status {
  phase: string
  requested: string
  cursor: number
  current_day: string | null
  event_time: string | null
  target_cutoff: string | null
  completed_through: string | null
  model_run_id: string | null
  heartbeat_at: string
  heartbeat_age_seconds: number
  error_code: string | null
  config: { total: number; first_day: string; last_day: string }
  counts: Record<string, number | null>
}

class SimulationError extends Error {
  status: number
  constructor(status: number) {
    super(
      status === 401
        ? "Access token was rejected."
        : `Request unavailable (${status}).`
    )
    this.status = status
  }
}

async function get<T>(path: string, token = "", body?: unknown): Promise<T> {
  const response = await fetch(`/api/${path}`, {
    method: body ? "POST" : "GET",
    headers: {
      Authorization: `Bearer ${token}`,
      "Content-Type": "application/json",
    },
    body: body ? JSON.stringify(body) : undefined,
  })
  if (!response.ok) throw new SimulationError(response.status)
  return response.json() as Promise<T>
}

function display(value: unknown): string {
  if (value == null) return "—"
  if (typeof value === "number")
    return value.toLocaleString(undefined, { maximumFractionDigits: 2 })
  if (typeof value === "boolean") return value ? "Yes" : "No"
  return String(value).replaceAll("_", " ")
}

function DataTable({
  rows,
  columns,
}: {
  rows: Row[]
  columns: [string, string][]
}) {
  if (!rows.length)
    return (
      <p className="py-8 text-muted-foreground">
        No data available for this view yet.
      </p>
    )
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-sm">
        <thead>
          <tr>
            {columns.map(([key, label]) => (
              <th
                key={key}
                className="border-b p-3 font-medium text-muted-foreground"
              >
                {label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, index) => (
            <tr
              key={String(row.source_id ?? row.id ?? index)}
              className="border-b last:border-0"
            >
              {columns.map(([key]) => (
                <td key={key} className="p-3 whitespace-nowrap">
                  {display(row[key])}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

export function SimulationApp() {
  const info = useQuery({
    queryKey: ["simulation-info"],
    queryFn: () => get<{ run_id: string }>("simulation/info"),
    retry: false,
  })
  if (info.error)
    return (
      <main className="mx-auto max-w-xl p-12">
        <h1 className="text-2xl font-semibold">Simulation unavailable</h1>
        <p className="mt-4">
          The session may have ended. Return to the launcher to start a new
          session.
        </p>
      </main>
    )
  if (!info.data)
    return (
      <p className="p-12" role="status">
        Connecting to simulation…
      </p>
    )
  return <Session key={info.data.run_id} runId={info.data.run_id} />
}

function Session({ runId }: { runId: string }) {
  const storageKey = `satim.simulation.${runId}.token`
  const [token, setToken] = useState(
    () => sessionStorage.getItem(storageKey) ?? ""
  )
  const [candidate, setCandidate] = useState("")
  const [loginError, setLoginError] = useState("")
  const [signingIn, setSigningIn] = useState(false)
  const queryClient = useQueryClient()
  async function signIn(event: React.FormEvent) {
    event.preventDefault()
    setSigningIn(true)
    try {
      await get("auth/me", candidate.trim())
      sessionStorage.setItem(storageKey, candidate.trim())
      setToken(candidate.trim())
      setCandidate("")
    } catch (error) {
      setLoginError((error as Error).message)
    } finally {
      setSigningIn(false)
    }
  }
  function signOut() {
    sessionStorage.removeItem(storageKey)
    setToken("")
    queryClient.removeQueries({ queryKey: [runId] })
  }
  if (!token)
    return (
      <main className="mx-auto flex min-h-svh max-w-lg flex-col justify-center gap-6 p-6">
        <RadioIcon className="size-10 text-primary" />
        <h1 className="text-3xl font-semibold">Transaction simulation</h1>
        <p className="text-muted-foreground">
          Temporary data · Main database unchanged
        </p>
        <form onSubmit={signIn} className="flex flex-col gap-4">
          <label htmlFor="simulation-token">Temporary access token</label>
          <input
            id="simulation-token"
            type="password"
            autoComplete="off"
            value={candidate}
            onChange={(e) => setCandidate(e.target.value)}
            className="rounded-lg border bg-background p-3"
            required
          />
          <p className="text-sm text-muted-foreground">
            Copy the token from the private file shown by the launcher.
          </p>
          {loginError && (
            <p role="alert" className="text-destructive">
              {loginError}
            </p>
          )}
          <Button type="submit" disabled={signingIn}>
            {signingIn ? "Checking access…" : "Open simulation"}
          </Button>
        </form>
      </main>
    )
  return <Console runId={runId} token={token} signOut={signOut} />
}

function Console({
  runId,
  token,
  signOut,
}: {
  runId: string
  token: string
  signOut: () => void
}) {
  const [tab, setTab] = useState("Overview")
  const [page, setPage] = useState(0)
  const [merchant, setMerchant] = useState("")
  const [follow, setFollow] = useState(true)
  const [endDate, setEndDate] = useState("")
  const [transactionStart, setTransactionStart] = useState("")
  const [transactionEnd, setTransactionEnd] = useState("")
  const [selectedRun, setSelectedRun] = useState("")
  const [selectedAnomaly, setSelectedAnomaly] = useState<Anomaly | null>(null)
  const [ending, setEnding] = useState(false)
  const client = useQueryClient()
  const status = useQuery({
    queryKey: [runId, "status"],
    queryFn: () => get<Status>("simulation/status", token),
    refetchInterval: 2_000,
    retry: false,
  })
  const overview = useQuery({
    queryKey: [runId, "overview", status.data?.model_run_id],
    queryFn: () =>
      get<{
        days: Row[]
        activity: Row[]
        merchants: Row[]
        metrics: Record<string, number>
      }>("simulation/overview", token),
    refetchInterval: 2_000,
    retry: false,
  })
  const transactions = useQuery({
    queryKey: [
      runId,
      "transactions",
      page,
      merchant,
      transactionStart,
      transactionEnd,
      status.data?.model_run_id,
    ],
    queryFn: () =>
      get<{ items: Row[] }>(
        `simulation/transactions?offset=${page * 50}${merchant ? `&merchant_id=${encodeURIComponent(merchant)}` : ""}${transactionStart ? `&start_date=${transactionStart}` : ""}${transactionEnd ? `&end_date=${transactionEnd}` : ""}`,
        token
      ),
    enabled: tab === "Transactions",
    refetchInterval: 2_000,
    retry: false,
  })
  const model = useQuery({
    queryKey: [runId, "merchant-days", selectedRun, status.data?.model_run_id],
    queryFn: () =>
      get<{ items: Row[] }>(
        `simulation/merchant-days${selectedRun ? `?model_run_id=${selectedRun}` : ""}`,
        token
      ),
    enabled: tab === "Merchants" || tab === "Overview",
    refetchInterval: selectedRun ? false : 2_000,
    retry: false,
  })
  const anomalies = useQuery({
    queryKey: [runId, "anomalies", status.data?.model_run_id],
    queryFn: () =>
      get<AnomalyList>(
        `anomalies?start_date=${status.data?.config.first_day}&limit=200`,
        token
      ),
    enabled: !!status.data && tab === "Anomalies",
    refetchInterval: 2_000,
    retry: false,
  })
  const explanation = useQuery({
    queryKey: [runId, "explanation", selectedAnomaly?.id],
    queryFn: () =>
      get<AnomalyExplanation>(
        `anomalies/${encodeURIComponent(selectedAnomaly!.id)}/explanation`,
        token
      ),
    enabled: !!selectedAnomaly,
    retry: false,
  })
  const system = useQuery({
    queryKey: [runId, "system"],
    queryFn: () => get<Row>("pipeline/status", token),
    enabled: tab === "System",
    refetchInterval: 2_000,
    retry: false,
  })
  const control = useMutation({
    mutationFn: (action: string) =>
      get("simulation/control", token, { action }),
    onSuccess: (_, action) => {
      if (action === "end") setEnding(true)
      void client.invalidateQueries({ queryKey: [runId, "status"] })
    },
  })
  const state = status.data
  const active =
    !!state && ["streaming", "draining", "scoring"].includes(state.phase)
  const unauthorized =
    status.error instanceof SimulationError && status.error.status === 401
  const stale = status.isError || (!!state && state.heartbeat_age_seconds > 15)
  const cutoff = follow ? state?.current_day : endDate
  function filtered(rows: Row[]) {
    return rows.filter(
      (r) =>
        (!merchant || r.merchant_id === merchant) &&
        (!cutoff || !r.day || String(r.day) <= cutoff)
    )
  }
  const failure = [
    overview,
    transactions,
    model,
    anomalies,
    explanation,
    system,
  ].find((q) => q.isError && q.fetchStatus !== "fetching")?.error
  if (ending)
    return (
      <main className="mx-auto max-w-xl p-12">
        <h1 className="text-2xl font-semibold">Ending simulation session</h1>
        <p className="mt-4">
          The launcher is removing the temporary environment. Check the terminal
          for cleanup confirmation.
        </p>
      </main>
    )
  return (
    <div className="min-h-svh bg-background text-foreground">
      <div className="border-b border-primary/30 bg-primary/10 px-6 py-3 text-sm font-medium">
        Simulation · Temporary data · Main database unchanged
      </div>
      <main className="mx-auto flex max-w-7xl flex-col gap-6 p-4 md:p-8">
        <header className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <p className="text-sm text-muted-foreground">SATIM · {runId}</p>
            <h1 className="mt-1 flex items-center gap-3 text-3xl font-semibold">
              <ActivityIcon className="text-primary" /> Transaction replay
            </h1>
          </div>
          <Button variant="outline" onClick={signOut}>
            Sign out
          </Button>
        </header>
        {(stale || unauthorized) && (
          <div
            role="alert"
            className="rounded-lg border border-destructive p-4"
          >
            {unauthorized
              ? "Access expired. Sign out and enter this session’s token."
              : "Progress is stale or disconnected. Displayed results may be out of date. The session may have ended."}
          </div>
        )}
        {status.isError && !state && (
          <p role="status">Waiting for simulation initialization…</p>
        )}
        {failure && (
          <p role="alert" className="text-destructive">
            {failure.message}
          </p>
        )}
        {state && (
          <>
            <Card>
              <CardContent className="flex flex-col gap-5 pt-6">
                <div className="flex flex-wrap items-center justify-between gap-4">
                  <div>
                    <p
                      className="text-xl font-semibold capitalize"
                      aria-live="polite"
                    >
                      {display(state.phase)}
                      {state.requested === "pause" && state.phase === "scoring"
                        ? " · Pausing after scoring"
                        : ""}
                    </p>
                    <p className="mt-1 text-sm text-muted-foreground">
                      Replay: {state.event_time ?? "Waiting to start"} · Scored
                      through:{" "}
                      {state.completed_through ?? "No simulated day scored yet"}{" "}
                      · Africa/Algiers
                    </p>
                  </div>
                  <div className="flex flex-wrap gap-2">
                    <Button
                      disabled={control.isPending || state.phase !== "ready"}
                      onClick={() => control.mutate("start")}
                    >
                      <PlayIcon />
                      Start
                    </Button>
                    <Button
                      variant="outline"
                      disabled={control.isPending || !active}
                      onClick={() => control.mutate("pause")}
                    >
                      <CirclePauseIcon />
                      Pause
                    </Button>
                    <Button
                      variant="outline"
                      disabled={control.isPending || state.phase !== "paused"}
                      onClick={() => control.mutate("resume")}
                    >
                      Resume
                    </Button>
                    <Button
                      variant="outline"
                      disabled={
                        control.isPending ||
                        !(active || ["paused", "ready"].includes(state.phase))
                      }
                      onClick={() => control.mutate("stop")}
                    >
                      Stop replay
                    </Button>
                    <Button
                      variant="destructive"
                      disabled={control.isPending}
                      onClick={() => control.mutate("end")}
                    >
                      End session
                    </Button>
                  </div>
                </div>
                <progress
                  aria-label="Replay progress"
                  value={state.cursor}
                  max={state.config.total}
                  className="h-3 w-full accent-primary"
                />
                <p className="text-sm text-muted-foreground">
                  {state.cursor.toLocaleString()} /{" "}
                  {state.config.total.toLocaleString()} rows ·{" "}
                  {state.config.first_day} – {state.config.last_day}. Stop
                  retains results; End session deletes temporary data.
                </p>
                {state.error_code && (
                  <p role="alert" className="text-destructive">
                    Replay failed: {state.error_code}. Completed results remain
                    available for inspection.
                  </p>
                )}
                {control.error && (
                  <p role="alert" className="text-destructive">
                    {control.error.message}
                  </p>
                )}
              </CardContent>
            </Card>
            <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
              {[
                ["Inserted", state.counts.inserted],
                ["Awaiting CDC", state.counts.awaiting_cdc],
                ["Published", state.counts.published],
                [
                  "Duplicates / quarantined",
                  `${state.counts.duplicates} / ${state.counts.quarantined}`,
                ],
              ].map(([label, value]) => (
                <Card key={String(label)}>
                  <CardContent className="pt-5">
                    <p className="text-sm text-muted-foreground">{label}</p>
                    <p className="mt-2 text-2xl font-semibold tabular-nums">
                      {display(value)}
                    </p>
                  </CardContent>
                </Card>
              ))}
            </div>
            <nav aria-label="Simulation views" className="flex flex-wrap gap-2">
              {[
                "Overview",
                "Transactions",
                "Merchants",
                "Anomalies",
                "System",
              ].map((name) => (
                <Button
                  key={name}
                  variant={tab === name ? "default" : "outline"}
                  onClick={() => setTab(name)}
                >
                  {name}
                </Button>
              ))}
            </nav>
            {tab === "Overview" && (
              <>
                <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
                  {[
                    [
                      "Accepted value (DZD)",
                      overview.data?.metrics.accepted_value,
                    ],
                    [
                      "Rejection rate",
                      overview.data?.metrics.rejection_rate == null
                        ? "—"
                        : `${(overview.data.metrics.rejection_rate * 100).toFixed(1)}%`,
                    ],
                    [
                      "Flagged merchant-days",
                      overview.data?.metrics.merchant_days,
                    ],
                    ["Model input exclusions", overview.data?.metrics.excluded],
                  ].map(([label, value]) => (
                    <Card key={String(label)}>
                      <CardContent className="pt-5">
                        <p className="text-sm text-muted-foreground">{label}</p>
                        <p className="mt-2 text-2xl font-semibold">
                          {display(value)}
                        </p>
                      </CardContent>
                    </Card>
                  ))}
                </div>
                <Card>
                  <CardHeader>
                    <CardTitle>Daily replay activity</CardTitle>
                  </CardHeader>
                  <CardContent>
                    {!!overview.data?.activity.length && (
                      <div
                        className="mb-5 h-56"
                        aria-label="Inserted transactions per historical day"
                      >
                        <ResponsiveContainer width="100%" height="100%">
                          <LineChart
                            data={overview.data.activity}
                            margin={{ left: 0, right: 20, top: 10, bottom: 10 }}
                          >
                            <CartesianGrid
                              strokeDasharray="3 3"
                              stroke="var(--border)"
                            />
                            <XAxis
                              dataKey="day"
                              tick={{
                                fill: "var(--muted-foreground)",
                                fontSize: 12,
                              }}
                            />
                            <YAxis
                              tick={{
                                fill: "var(--muted-foreground)",
                                fontSize: 12,
                              }}
                            />
                            <Tooltip
                              contentStyle={{
                                background: "var(--background)",
                                borderColor: "var(--border)",
                              }}
                            />
                            <Line
                              dataKey="transactions"
                              name="Inserted transactions"
                              stroke="var(--primary)"
                              strokeWidth={2}
                              dot={false}
                              isAnimationActive={false}
                            />
                          </LineChart>
                        </ResponsiveContainer>
                      </div>
                    )}
                    <DataTable
                      rows={overview.data?.activity ?? []}
                      columns={[
                        ["day", "Historical day"],
                        ["transactions", "Inserted transactions"],
                        ["merchants", "Active merchants"],
                      ]}
                    />
                  </CardContent>
                </Card>
                <Card>
                  <CardHeader>
                    <CardTitle>Daily model runs</CardTitle>
                  </CardHeader>
                  <CardContent>
                    <DataTable
                      rows={overview.data?.days ?? []}
                      columns={[
                        ["cutoff", "Scored through"],
                        ["state", "Status"],
                        ["completed_at", "Completed at"],
                        ["duration_seconds", "Duration (seconds)"],
                        ["error_code", "Error"],
                      ]}
                    />
                    <p className="mt-4 text-sm text-muted-foreground">
                      Predictions are merchant-day results. Each day closes
                      after its final row is processed; no real-day wait is
                      required. Forecasts and saved offline reports are
                      unavailable in this console.
                    </p>
                  </CardContent>
                </Card>
              </>
            )}
            {tab === "Transactions" && (
              <Card>
                <CardHeader>
                  <CardTitle>Replay transactions</CardTitle>
                </CardHeader>
                <CardContent>
                  <div className="mb-4 flex flex-wrap items-center gap-3 text-sm">
                    <label>
                      Merchant{" "}
                      <input
                        className="ml-2 rounded border bg-background p-2"
                        value={merchant}
                        onChange={(e) => {
                          setMerchant(e.target.value)
                          setPage(0)
                        }}
                        placeholder="All merchants"
                      />
                    </label>
                    <label>
                      From{" "}
                      <input
                        className="ml-2 rounded border bg-background p-2"
                        type="date"
                        value={transactionStart}
                        onChange={(e) => {
                          setTransactionStart(e.target.value)
                          setPage(0)
                        }}
                      />
                    </label>
                    <label>
                      Through{" "}
                      <input
                        className="ml-2 rounded border bg-background p-2"
                        type="date"
                        value={transactionEnd}
                        onChange={(e) => {
                          setTransactionEnd(e.target.value)
                          setPage(0)
                        }}
                      />
                    </label>
                    <Button
                      variant="outline"
                      onClick={() => {
                        setMerchant("")
                        setTransactionStart("")
                        setTransactionEnd("")
                        setPage(0)
                      }}
                    >
                      Clear filters
                    </Button>
                  </div>
                  <DataTable
                    rows={(transactions.data?.items ?? []).map((r) => {
                      const prediction = r.prediction as Row | null
                      return {
                        ...r,
                        model:
                          r.model_state ??
                          (String(r.transaction_date).slice(0, 10) >
                          (state.completed_through ?? "")
                            ? "awaiting day close"
                            : "awaiting model"),
                        score: prediction?.anomaly_score,
                        anomaly: prediction ? !!prediction.is_anomaly : null,
                      }
                    })}
                    columns={[
                      ["csv_row", "CSV row"],
                      ["source_id", "Source ID"],
                      ["merchant_id", "Merchant"],
                      ["transaction_date", "Historical time"],
                      ["amount", "Amount (DZD)"],
                      ["state", "Processing"],
                      ["canonical_id", "Canonical ID"],
                      ["model", "Merchant-day state"],
                      ["score", "Score / 100"],
                      ["anomaly", "Anomaly"],
                    ]}
                  />
                  <div className="mt-4 flex items-center gap-3">
                    <Button
                      variant="outline"
                      disabled={page === 0}
                      onClick={() => setPage(page - 1)}
                    >
                      Newer
                    </Button>
                    <span>Page {page + 1}</span>
                    <Button
                      variant="outline"
                      disabled={(transactions.data?.items.length ?? 0) < 50}
                      onClick={() => setPage(page + 1)}
                    >
                      Older
                    </Button>
                  </div>
                </CardContent>
              </Card>
            )}
            {tab === "Merchants" && (
              <Card>
                <CardHeader>
                  <CardTitle>Merchant-day predictions</CardTitle>
                </CardHeader>
                <CardContent>
                  <div className="mb-5 flex flex-wrap gap-4 text-sm">
                    <label>
                      Merchant{" "}
                      <select
                        className="ml-2 rounded border bg-background p-2"
                        value={merchant}
                        onChange={(e) => setMerchant(e.target.value)}
                      >
                        <option value="">All merchants</option>
                        {overview.data?.merchants.map((m) => (
                          <option key={String(m.merchant_id)}>
                            {String(m.merchant_id)}
                          </option>
                        ))}
                      </select>
                    </label>
                    <label>
                      Run{" "}
                      <select
                        className="ml-2 rounded border bg-background p-2"
                        value={selectedRun}
                        onChange={(e) => setSelectedRun(e.target.value)}
                      >
                        <option value="">Latest completed</option>
                        {overview.data?.days
                          .filter((d) => d.state === "completed")
                          .map((d) => (
                            <option key={String(d.id)} value={String(d.id)}>
                              {String(d.cutoff)}
                            </option>
                          ))}
                      </select>
                    </label>
                    <label className="flex items-center gap-2">
                      <input
                        type="checkbox"
                        checked={follow}
                        onChange={(e) => setFollow(e.target.checked)}
                      />
                      Follow replay
                    </label>
                    {!follow && (
                      <input
                        aria-label="End date"
                        type="date"
                        value={endDate}
                        onChange={(e) => setEndDate(e.target.value)}
                        className="rounded border bg-background p-2"
                      />
                    )}
                  </div>
                  <DataTable
                    rows={filtered(model.data?.items ?? [])}
                    columns={[
                      ["merchant_id", "Merchant"],
                      ["day", "Day"],
                      ["n_tx", "Model transactions"],
                      ["anomaly_score", "Score / 100"],
                      ["is_anomaly", "Flagged"],
                      ["signal", "Signal"],
                      ["health", "Health"],
                    ]}
                  />
                </CardContent>
              </Card>
            )}
            {tab === "Anomalies" && (
              <Card>
                <CardHeader>
                  <CardTitle>Operational anomaly episodes</CardTitle>
                </CardHeader>
                <CardContent>
                  {!anomalies.data?.items.length && (
                    <p className="py-6 text-muted-foreground">
                      No episodes available in the replay period yet.
                    </p>
                  )}
                  <ul className="divide-y">
                    {anomalies.data?.items.map((a) => (
                      <li
                        key={a.id}
                        className="flex flex-wrap items-center justify-between gap-3 py-4"
                      >
                        <div>
                          <p className="font-medium">
                            {a.merchant_id} · {a.anomaly_type}
                          </p>
                          <p className="text-sm text-muted-foreground">
                            {a.period.start_date} – {a.period.end_date} · Score{" "}
                            {(a.score * 100).toFixed(1)} · {a.criticality}
                          </p>
                        </div>
                        <Button
                          variant="outline"
                          onClick={() => setSelectedAnomaly(a)}
                        >
                          View explanation
                        </Button>
                      </li>
                    ))}
                  </ul>
                  {selectedAnomaly && (
                    <section className="mt-6 rounded-lg border p-5">
                      <div className="flex justify-between gap-3">
                        <h2 className="font-semibold">
                          {selectedAnomaly.merchant_id} ·{" "}
                          {selectedAnomaly.period.start_date}
                        </h2>
                        <Button
                          variant="ghost"
                          onClick={() => setSelectedAnomaly(null)}
                        >
                          Close
                        </Button>
                      </div>
                      <p className="mt-2 text-sm text-muted-foreground">
                        Pinned to run {selectedAnomaly.run_id}
                      </p>
                      <p className="mt-4">
                        {explanation.data?.explanation ??
                          "Loading grounded explanation…"}
                      </p>
                      <ul className="mt-3 list-inside list-disc text-sm">
                        {explanation.data?.contributing_factors.map((f) => (
                          <li key={f}>{f}</li>
                        ))}
                      </ul>
                      <Button
                        className="mt-4"
                        variant="outline"
                        onClick={() => {
                          setTab("Transactions")
                          setPage(0)
                          setMerchant(selectedAnomaly.merchant_id)
                          setTransactionStart(
                            selectedAnomaly.period.start_date ?? ""
                          )
                          setTransactionEnd(
                            selectedAnomaly.period.end_date ?? ""
                          )
                        }}
                      >
                        Inspect replay transactions
                      </Button>
                    </section>
                  )}
                </CardContent>
              </Card>
            )}
            {tab === "System" && (
              <Card>
                <CardHeader>
                  <CardTitle>Pipeline health</CardTitle>
                </CardHeader>
                <CardContent>
                  <p className="mb-4 text-sm">
                    Commit-to-publication p95:{" "}
                    {display(state.counts.publication_p95_ms)} ms · Pending
                    publication: {display(state.counts.pending_publication)}
                  </p>
                  <pre className="max-h-[36rem] overflow-auto rounded-lg bg-muted p-4 text-sm">
                    {JSON.stringify(
                      system.data ?? { state: "Loading…" },
                      null,
                      2
                    )}
                  </pre>
                </CardContent>
              </Card>
            )}
          </>
        )}
      </main>
    </div>
  )
}
