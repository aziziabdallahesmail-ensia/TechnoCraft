import clsx from "clsx";
import { Check, ChevronRight, History, Network, UserPlus } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { fmt, post, useApi, useApp } from "../api";
import { Card, Empty, Loading, PageHeader, ScorePill, SignalTag, StatusBadge } from "../components/ui";

const COMP_LABEL: Record<string, string> = { impact: "Business impact", urgency: "Urgency", confidence: "Confidence", breadth: "Breadth", actionability: "Actionability" };

export default function Triage() {
  const { meta, filters } = useApp();
  const [sp] = useSearchParams();
  const [asOf, setAsOf] = useState(sp.get("as_of") || filters.end || meta!.last_date);
  const [focus, setFocus] = useState<string | null>(sp.get("focus"));
  const [showResolved, setShowResolved] = useState(true);
  const [tick, setTick] = useState(0);
  const { data } = useApi<any[]>("/incidents", { as_of: asOf }, [tick]);
  const testDates = meta!.dates.filter((d) => d > meta!.train_end);
  const idx = meta!.dates.indexOf(asOf);

  useEffect(() => {
    if (data && !focus && data.length) setFocus(data[0].incident_id);
  }, [data, focus]);

  const list = (data || []).filter((i) => showResolved || i.status !== "Resolved");
  const sel = (data || []).find((i) => i.incident_id === focus);

  const act = async (action: string, extra: any = {}) => {
    if (!sel) return;
    await post(`/incidents/${sel.incident_id}/actions`, { action, ...extra });
    setTick((t) => t + 1);
  };

  return (
    <div>
      <PageHeader title="Triage queue — what first"
        subtitle="Simultaneous anomalies sharing a root cause are merged into one incident, then ranked strictly by impact, urgency, confidence, breadth and actionability." />
      <Card className="mb-4" title={<span className="flex items-center gap-2"><History size={15} /> Replay — queue as of {fmt.dayLong(asOf)}</span>}
        subtitle="Move the cursor to watch incidents open, escalate, recover and resolve using only data available up to that day.">
        <input type="range" min={meta!.dates.indexOf(testDates[0]) - 10} max={meta!.dates.length - 1} value={idx}
          onChange={(e) => { setAsOf(meta!.dates[+e.target.value]); setFocus(null); }} className="w-full accent-[rgb(var(--accent))]" aria-label="As-of date" />
        <div className="mt-1 flex justify-between text-[11px] text-muted tnum">
          <span>{meta!.dates[meta!.dates.indexOf(testDates[0]) - 10]}</span><span>{meta!.last_date}</span>
        </div>
      </Card>
      <div className="grid gap-4 xl:grid-cols-5">
        <Card className="xl:col-span-2" pad={false} title={`${list.length} incidents`}
          right={<label className="flex items-center gap-1.5 text-xs text-muted"><input type="checkbox" checked={showResolved} onChange={(e) => setShowResolved(e.target.checked)} /> show resolved</label>}>
          {!data ? <Loading /> : list.length === 0 ? <Empty>No incident up to this date.</Empty> : (
            <ul className="max-h-[70vh] divide-y divide-line overflow-y-auto">
              {list.map((i) => (
                <li key={i.incident_id}>
                  <button onClick={() => setFocus(i.incident_id)} className={clsx("flex w-full items-start gap-3 px-4 py-3 text-left hover:bg-raised", focus === i.incident_id && "bg-accent/5 ring-1 ring-inset ring-accent/30")}>
                    <span className="mt-0.5 grid h-7 w-7 shrink-0 place-items-center rounded-full bg-raised text-sm font-semibold tnum">{i.rank}</span>
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center gap-1.5 text-sm font-medium">{i.systemic && <Network size={14} className="text-accent" />}<span className="truncate">{i.title}</span></div>
                      <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-muted">
                        <StatusBadge status={i.status} />
                        <span>{i.start}{i.end !== i.start ? ` → ${i.end}` : ""}</span>
                        <span>{fmt.dzd(i.impact_dzd)}</span>
                        {i.acknowledged && <span className="text-good">· handled</span>}
                      </div>
                    </div>
                    <div className="text-right">
                      <div className="text-base font-semibold tnum">{Math.round(i.priority_score)}</div>
                      <div className="text-[10px] text-muted">priority</div>
                    </div>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </Card>
        <div className="xl:col-span-3">
          {!sel ? <Card><Empty>Select an incident.</Empty></Card> : (
            <Card title={<span className="text-base">#{sel.rank} · {sel.title}</span>}
              subtitle={<>{sel.incident_id} · {sel.scope} incident · {sel.days} day(s) · {sel.n_merchants} merchant(s)</>}
              right={<StatusBadge status={sel.status} />}>
              <div className="grid gap-4 md:grid-cols-2">
                <div className="space-y-3">
                  <div>
                    <div className="text-xs font-semibold uppercase tracking-wide text-muted">Who acts</div>
                    <div className="mt-1 text-sm font-medium">{sel.owner}</div>
                  </div>
                  <div>
                    <div className="text-xs font-semibold uppercase tracking-wide text-muted">What to do first</div>
                    <ol className="mt-1 list-decimal space-y-1 pl-4 text-sm">{sel.first_steps.map((s: string) => <li key={s}>{s}</li>)}</ol>
                  </div>
                  {sel.root_cause && (
                    <div className="rounded-lg bg-accent/5 p-3 text-sm"><div className="mb-1 text-xs font-semibold text-accent">Root-cause hypothesis</div>{sel.root_cause}</div>
                  )}
                </div>
                <div>
                  <div className="text-xs font-semibold uppercase tracking-wide text-muted">Why this rank (priority {sel.priority_score.toFixed(1)}/100)</div>
                  <div className="mt-2 space-y-2">
                    {Object.entries(sel.priority_components).map(([k, v]: any) => (
                      <div key={k}>
                        <div className="flex justify-between text-xs"><span>{COMP_LABEL[k]}</span><span className="tnum">{(v * 100).toFixed(0)}%</span></div>
                        <div className="mt-0.5 h-1.5 rounded-full bg-raised"><div className="h-full rounded-full bg-accent" style={{ width: `${v * 100}%` }} /></div>
                      </div>
                    ))}
                  </div>
                  <div className="mt-3 grid grid-cols-2 gap-2 text-xs">
                    <div className="rounded-lg bg-raised p-2"><div className="text-muted">Estimated impact</div><div className="text-sm font-semibold">{fmt.dzd(sel.impact_dzd)}</div></div>
                    <div className="rounded-lg bg-raised p-2"><div className="text-muted">Peak anomaly score</div><div className="text-sm font-semibold">{Math.round(sel.peak_score)}</div></div>
                  </div>
                </div>
              </div>
              <div className="mt-4">
                <div className="mb-1 text-xs font-semibold uppercase tracking-wide text-muted">Affected merchants</div>
                <div className="flex flex-wrap gap-1.5">
                  {sel.merchants.map((m: string) => (
                    <Link key={m} to={`/anomaly/${m}/${sel.systemic ? sel.start : sel.end}`} className="inline-flex items-center gap-1 rounded-md border border-line px-2 py-1 text-xs hover:bg-raised">{m}<ChevronRight size={12} /></Link>
                  ))}
                </div>
              </div>
              <div className="mt-4 flex flex-wrap gap-2 border-t border-line pt-3">
                <button className="btn" onClick={() => act("ack")}><Check size={14} /> Acknowledge</button>
                <button className="btn" onClick={() => { const a = prompt("Assign to (team or person)", sel.owner); if (a) act("assign", { assignee: a }); }}><UserPlus size={14} /> Assign</button>
                <button className="btn" onClick={() => { const n = prompt("Note"); if (n) act("note", { note: n }); }}>Add note</button>
                <span className="self-center text-[11px] text-muted">Actions are logged separately — raw data is never modified.</span>
              </div>
              {sel.actions?.length > 0 && (
                <ul className="mt-3 space-y-1 text-xs text-muted">
                  {sel.actions.map((a: any) => <li key={a.id}>{a.created_at} · <b className="text-ink">{a.action}</b> {a.assignee ? `→ ${a.assignee}` : ""} {a.note || ""}</li>)}
                </ul>
              )}
            </Card>
          )}
          {sel && <IncidentDays sel={sel} />}
        </div>
      </div>
    </div>
  );
}

function IncidentDays({ sel }: { sel: any }) {
  const { data } = useApi<any[]>("/anomalies", { start: sel.start, end: sel.end });
  const rows = (data || []).filter((a) => sel.merchants.includes(a.merchant_id) && (sel.systemic ? a.incident_id === sel.incident_id : true));
  return (
    <Card className="mt-4" title="Anomalous merchant-days in this incident" pad={false}>
      <table className="w-full">
        <thead><tr className="border-b border-line"><th className="th">Merchant</th><th className="th">Date</th><th className="th">Signal</th><th className="th">Observed / expected</th><th className="th">Score</th><th /></tr></thead>
        <tbody>
          {rows.map((a) => (
            <tr key={a.merchant_id + a.date} className="border-b border-line last:border-0 hover:bg-raised">
              <td className="td font-medium">{a.merchant_id}</td><td className="td tnum whitespace-nowrap">{a.date}</td>
              <td className="td"><SignalTag signal={a.signal} label={a.signal_label} /></td>
              <td className="td tnum text-muted">{a.indicator_kind?.endsWith("rate") ? `${fmt.pct(a.observed, 0)} vs ${fmt.pct(a.expected, 0)}` : a.indicator_kind === "value" ? `${fmt.dzd(a.observed)} vs ${fmt.dzd(a.expected)}` : `${a.observed ?? "—"} vs ${a.expected?.toFixed?.(1) ?? "—"}`}</td>
              <td className="td"><ScorePill score={a.score} /></td>
              <td className="td"><Link className="text-xs font-medium text-accent" to={`/anomaly/${a.merchant_id}/${a.date}`}>Explain →</Link></td>
            </tr>
          ))}
        </tbody>
      </table>
    </Card>
  );
}
