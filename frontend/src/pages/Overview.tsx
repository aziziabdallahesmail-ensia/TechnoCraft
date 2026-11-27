import { AlertTriangle, ArrowRight, Ban, Coins, Receipt, ShieldCheck, Store } from "lucide-react";
import { Link, useNavigate } from "react-router-dom";
import { fmt, useApi, useApp } from "../api";
import { ActivityChart, HBar, Heatmap, Legend } from "../components/charts";
import { Card, ErrorBox, Loading, SignalTag, Stat, StatusBadge } from "../components/ui";

export default function Overview() {
  const { filters, meta, openAssistant } = useApp();
  const nav = useNavigate();
  const p = { start: filters.start, end: filters.end, channel: filters.channel, category: filters.category };
  const k = useApi("/kpis", p);
  const s = useApi<any[]>("/series", p);
  const h = useApi<any[]>("/heatmap", { start: filters.start, end: filters.end, category: filters.category });
  const inc = useApi<any[]>("/incidents", { as_of: filters.end });
  const ch = useApi<any[]>("/breakdown/channel", p);
  const an = useApi<any[]>("/anomalies", { start: filters.start, end: filters.end, category: filters.category });

  if (k.error) return <ErrorBox error={k.error} />;
  const c = k.data?.current;
  const open = (inc.data || []).filter((i) => i.status !== "Resolved");
  const top = (inc.data || []).slice(0, 5);
  const bySignal: Record<string, number> = {};
  (an.data || []).forEach((a) => (bySignal[a.signal_label] = (bySignal[a.signal_label] || 0) + 1));

  return (
    <div className="space-y-4">
      {/* 1 — the situation in one sentence */}
      <div className={`card flex flex-wrap items-center justify-between gap-3 px-4 py-3 ${open.length ? "border-crit/40" : "border-good/40"}`}>
        <div className="flex items-center gap-3">
          {open.length ? <AlertTriangle className="text-crit" size={22} /> : <ShieldCheck className="text-good" size={22} />}
          <div>
            <div className="text-sm font-semibold">
              {open.length ? `${open.length} incident${open.length > 1 ? "s" : ""} need attention as of ${filters.end}` : `No open incident as of ${filters.end}`}
            </div>
            <div className="text-xs text-muted">
              {top[0] ? <>Start with <b className="text-ink">#{top[0].rank} {top[0].title}</b> — {top[0].status.toLowerCase()}, owner {top[0].owner}.</> : "Network operating within its normal range."}
            </div>
          </div>
        </div>
        <div className="flex gap-2">
          <button className="btn" onClick={() => openAssistant("What should I handle first?")}>Ask why</button>
          <Link to="/triage" className="btn-primary">Open triage queue <ArrowRight size={14} /></Link>
        </div>
      </div>

      {/* 2 — KPIs */}
      {!c ? <Loading /> : (
        <div className="grid grid-cols-2 gap-3 xl:grid-cols-5">
          <Stat label="Transactions" value={fmt.int(c.transactions)} delta={k.data.delta.transactions} hint="vs previous period" icon={<Receipt size={14} />} />
          <Stat label="Accepted value" value={fmt.dzd(c.value)} delta={k.data.delta.value} hint="vs previous period" icon={<Coins size={14} />} />
          <Stat label="Rejection rate" value={fmt.pct(c.rejection_rate)} delta={k.data.delta.rejection_rate} deltaGood="down" hint="vs previous period" icon={<Ban size={14} />} />
          <Stat label="Anomalous merchant-days" value={c.anomalies} hint={`${c.episodes} episodes · ${c.critical} critical`} icon={<AlertTriangle size={14} />} />
          <Stat label="Merchants affected" value={`${c.merchants_affected} / ${c.active_merchants}`} hint="at least one anomaly" icon={<Store size={14} />} />
        </div>
      )}

      {/* 3 — trend + priorities */}
      <div className="grid gap-4 xl:grid-cols-3">
        <Card className="xl:col-span-2" title="Network activity vs expected"
          subtitle="Expected = sum of each merchant's own baseline (weekday & holiday adjusted). Red markers: days with anomalies — click to drill down."
          right={<Legend items={[{ label: "Observed", color: "var(--c-series)" }, { label: "Expected", color: "var(--c-expected)", dashed: true }, { label: "Anomaly day", color: "var(--c-critical)", dot: true }]} />}>
          {s.data ? <ActivityChart data={s.data.map((d) => ({ ...d, observed: d.transactions }))} holidays={meta?.holidays}
            trainEnd={meta?.train_end} onPick={(d) => nav(`/anomalies?start=${d.date}&end=${d.date}`)} /> : <Loading />}
        </Card>
        <Card title="What first — priority queue" subtitle={`Strict ranking as of ${filters.end}`} right={<Link to="/triage" className="text-xs font-medium text-accent">All →</Link>} pad={false}>
          {!inc.data ? <Loading /> : (
            <ul className="divide-y divide-line">
              {top.map((i) => (
                <li key={i.incident_id}>
                  <Link to={`/triage?focus=${i.incident_id}`} className="flex items-start gap-3 px-4 py-2.5 hover:bg-raised">
                    <span className="mt-0.5 grid h-6 w-6 shrink-0 place-items-center rounded-full bg-raised text-xs font-semibold tnum">{i.rank}</span>
                    <div className="min-w-0 flex-1">
                      <div className="truncate text-sm font-medium">{i.title}</div>
                      <div className="mt-0.5 flex flex-wrap items-center gap-2 text-xs text-muted">
                        <StatusBadge status={i.status} /><span>{i.start}{i.end !== i.start ? ` → ${i.end}` : ""}</span><span>{fmt.dzd(i.impact_dzd)}</span>
                      </div>
                    </div>
                    <span className="text-sm font-semibold tnum">{Math.round(i.priority_score)}</span>
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>

      {/* 4 — where & when */}
      <Card title="Anomaly map — merchants × days" subtitle="Each cell is one merchant-day coloured by anomaly score. Click a cell for its explanation.">
        {h.data ? <Heatmap rows={h.data} holidays={meta?.holidays} onCell={(m, d) => nav(`/anomaly/${m}/${d}`)} /> : <Loading />}
      </Card>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="Rejection rate by payment channel" subtitle="Selected period">
          {ch.data ? <HBar items={ch.data.filter((x) => x.transactions > 20).map((x) => ({ label: x.key, value: x.rejection_rate, sub: `${fmt.int(x.transactions)} payments · ${fmt.dzd(x.value)}` }))} fmtV={(v) => fmt.pct(v)} /> : <Loading />}
        </Card>
        <Card title="Detected anomalies by type" subtitle="Merchant-days in the selected period">
          {an.data ? (Object.keys(bySignal).length ? (
            <div className="space-y-2">
              {Object.entries(bySignal).sort((a, b) => b[1] - a[1]).map(([k2, v]) => {
                const code = Object.entries(meta?.signals || {}).find(([, x]) => x.label === k2)?.[0];
                return (
                  <div key={k2} className="flex items-center justify-between">
                    <SignalTag signal={code} label={k2} />
                    <div className="flex items-center gap-2">
                      <div className="h-1.5 w-32 rounded-full bg-raised"><div className="h-full rounded-full bg-accent" style={{ width: `${(v / Math.max(...Object.values(bySignal))) * 100}%` }} /></div>
                      <span className="w-6 text-right text-sm font-medium tnum">{v}</span>
                    </div>
                  </div>
                );
              })}
            </div>) : <div className="text-sm text-muted">No anomaly in this period.</div>) : <Loading />}
        </Card>
      </div>
    </div>
  );
}
