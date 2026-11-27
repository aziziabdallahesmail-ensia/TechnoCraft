import { FileText, Receipt } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { fmt, useApi, useApp } from "../api";
import { ActivityChart, HBar, heatColor, Legend } from "../components/charts";
import { ForecastChart } from "./Forecast";
import { Card, CritBadge, ErrorBox, HealthRing, Loading, PageHeader, SignalTag, Stat, StatusBadge } from "../components/ui";

const METRICS = [
  { k: "n_tx", label: "Transactions", exp: "expected", band: true, f: fmt.int },
  { k: "value", label: "Accepted value", exp: "expected_value", band: false, f: fmt.dzd },
  { k: "rejection_rate", label: "Rejection rate", exp: "expected_rejection", band: false, f: (v: number) => fmt.pct(v) },
];

export default function MerchantDetail() {
  const { id } = useParams();
  const nav = useNavigate();
  const { meta } = useApp();
  const [metric, setMetric] = useState(0);
  const { data, error } = useApi(`/merchants/${id}`);
  if (error) return <ErrorBox error={error} />;
  if (!data) return <Loading />;
  const M = METRICS[metric];
  const series = data.series.map((r: any) => ({ ...r, observed: r[M.k], expected: r[M.exp], lower: M.band ? r.lower : undefined, upper: M.band ? r.upper : undefined }));
  const hm = data.hourly_heatmap;
  const maxH = Math.max(1, ...hm.values.flat());

  return (
    <div className="space-y-6">
      <PageHeader title={<span className="flex items-center gap-3"><HealthRing value={data.health} /> {data.merchant_id}</span>}
        subtitle={<>{data.category} · onboarded {data.onboarded} · baseline: {data.baseline_mode.replace("_", " ")}</>}
        right={<div className="flex gap-2">
          <StatusBadge status={data.status} />
          <Link className="btn" to={`/transactions?merchant=${id}`}><Receipt size={14} /> Transactions</Link>
          <Link className="btn-primary" to={`/brief/${id}`}><FileText size={14} /> Bank brief</Link>
        </div>} />
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <Stat label="Transactions (all period)" value={fmt.int(data.kpis.transactions)} />
        <Stat label="Accepted value" value={fmt.dzd(data.kpis.value)} />
        <Stat label="Rejection rate" value={fmt.pct(data.kpis.rejection_rate)} />
        <Stat label="Anomalous days" value={data.kpis.anomalies} hint={`${data.episodes.length} episodes`} />
      </div>
      <Card title="Activity against its own expected range" subtitle="Band = expected ±2σ (weekday & holiday adjusted, rebuilt daily from normal days only). Click a day to explain it."
        right={<div className="flex gap-1">{METRICS.map((m, i) => <button key={m.k} onClick={() => setMetric(i)} className={`rounded-md px-2 py-1 text-xs ${i === metric ? "bg-accent text-white" : "text-muted hover:bg-raised"}`}>{m.label}</button>)}</div>}>
        <ActivityChart data={series} y="observed" yLabel={M.label} valueFmt={M.f} holidays={meta!.holidays} trainEnd={meta!.train_end}
          onPick={(r) => nav(`/anomaly/${id}/${r.date}`)} height={280} />
        <div className="mt-2"><Legend items={[{ label: "Observed", color: "var(--c-series)" }, { label: "Expected", color: "var(--c-expected)", dashed: true }, { label: "Anomaly", color: "var(--c-critical)", dot: true }]} /></div>
      </Card>
      <div className="grid gap-6 xl:grid-cols-3">
        <Card title="Episodes" pad={false} className="xl:col-span-2">
          {data.episodes.length === 0 ? <div className="p-4 text-sm text-muted">No anomaly episode.</div> : (
            <table className="w-full"><thead><tr className="border-b border-line"><th className="th">Period</th><th className="th">Signal</th><th className="th">Days</th><th className="th">Peak score</th><th className="th">Criticality</th><th /></tr></thead>
              <tbody>{data.episodes.map((e: any) => (
                <tr key={e.episode_id} className="border-b border-line last:border-0 hover:bg-raised">
                  <td className="td tnum">{e.start}{e.end !== e.start ? ` → ${e.end}` : ""}</td><td className="td"><SignalTag signal={e.signal} label={meta!.signals[e.signal]?.label} /></td>
                  <td className="td tnum">{e.days}</td><td className="td tnum">{Math.round(e.peak_score)}</td><td className="td"><CritBadge level={e.criticality} /></td>
                  <td className="td"><Link className="text-xs font-medium text-accent" to={`/anomaly/${id}/${e.start}`}>Explain →</Link></td>
                </tr>))}</tbody></table>
          )}
        </Card>
        <Card title="Payment channels" subtitle="Volume share & rejection rate">
          <HBar items={data.channels.map((c: any) => ({ label: c.key, value: c.transactions, sub: `rejection ${fmt.pct(c.rejection_rate)}` }))} fmtV={fmt.int} />
        </Card>
      </div>
      <div className="grid gap-6 xl:grid-cols-2">
        <Card title="Hour × day activity" subtitle="Darker = more payments; empty rows reveal interruptions">
          <div className="overflow-x-auto">
            <div className="grid gap-px" style={{ gridTemplateColumns: `70px repeat(24, minmax(10px, 1fr))` }}>
              <div />{Array.from({ length: 24 }, (_, h) => <div key={h} className="text-center text-[9px] text-muted">{h % 3 === 0 ? h : ""}</div>)}
              {hm.dates.slice(-35).map((d: string, i: number) => {
                const row = hm.values.slice(-35)[i];
                return [<div key={d} className="pr-1 text-right text-[10px] text-muted tnum">{d.slice(5)}</div>,
                  ...row.map((v: number, h: number) => <div key={d + h} title={`${d} ${h}:00 — ${v} payments`} className="h-2.5 rounded-[2px]" style={{ background: v ? heatColor(20 + (v / maxH) * 80) : "var(--c-grid)" }} />)];
              })}
            </div>
          </div>
        </Card>
        {data.forecast && <Card title="Look ahead — next 7 days" subtitle="P50 with 80% conformal interval"><ForecastChart fc={data.forecast} height={240} /></Card>}
      </div>
    </div>
  );
}
