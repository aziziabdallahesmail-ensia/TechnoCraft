import { Download } from "lucide-react";
import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { fmt, indicatorValue, useApi, useApp } from "../api";
import { Card, CritBadge, Empty, Loading, PageHeader, ScorePill, SignalTag } from "../components/ui";

export default function Anomalies() {
  const { filters, meta } = useApp();
  const [sp] = useSearchParams();
  const [signal, setSignal] = useState("");
  const [crit, setCrit] = useState("");
  const [watch, setWatch] = useState(false);
  const start = sp.get("start") || filters.start;
  const end = sp.get("end") || filters.end;
  const { data, loading } = useApi<any[]>("/anomalies", { start, end, category: filters.category, signal, criticality: crit, include_watch: watch, merchant: sp.get("merchant") });

  const csv = () => {
    if (!data) return;
    const cols = ["merchant_id", "date", "signal", "score", "criticality", "observed", "expected", "impact_dzd", "headline"];
    const body = [cols.join(","), ...data.map((r) => cols.map((c) => JSON.stringify(r[c] ?? "")).join(","))].join("\n");
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([body], { type: "text/csv" }));
    a.download = `anomalies_${start}_${end}.csv`;
    a.click();
  };

  return (
    <div>
      <PageHeader title="Detected anomalies" subtitle={`${start} → ${end} · every row links to its grounded explanation`}
        right={<button className="btn" onClick={csv}><Download size={14} /> Export CSV</button>} />
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <select className="input text-xs" value={signal} onChange={(e) => setSignal(e.target.value)} aria-label="Signal">
          <option value="">All signals</option>
          {Object.entries(meta!.signals).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
        </select>
        <select className="input text-xs" value={crit} onChange={(e) => setCrit(e.target.value)} aria-label="Criticality">
          <option value="">All criticality levels</option>
          {["Critical", "High", "Medium"].map((c) => <option key={c}>{c}</option>)}
        </select>
        <label className="flex items-center gap-1.5 text-xs text-muted"><input type="checkbox" checked={watch} onChange={(e) => setWatch(e.target.checked)} /> include "watch" days (score ≥ {meta!.thresholds.extend}, not flagged)</label>
      </div>
      <Card pad={false}>
        {loading ? <Loading /> : !data?.length ? <Empty>No anomaly matches these filters.</Empty> : (
          <div className="overflow-x-auto">
            <table className="w-full">
              <thead><tr className="border-b border-line">
                <th className="th">Merchant</th><th className="th">Date</th><th className="th">What happened</th><th className="th">Observed</th><th className="th">Expected</th>
                <th className="th">Score</th><th className="th">Criticality</th><th className="th">Est. impact</th><th className="th">Owner</th><th />
              </tr></thead>
              <tbody>
                {data.map((a) => (
                  <tr key={a.merchant_id + a.date} className={`border-b border-line last:border-0 hover:bg-raised ${a.flagged ? "" : "opacity-60"}`}>
                    <td className="td"><Link to={`/merchants/${a.merchant_id}`} className="font-medium hover:text-accent">{a.merchant_id}</Link><div className="text-[11px] text-muted">{a.category}</div></td>
                    <td className="td tnum whitespace-nowrap">{a.date}{meta!.holidays[a.date] && <div className="text-[11px] text-warn">holiday</div>}</td>
                    <td className="td"><SignalTag signal={a.signal} label={a.signal_label} />{a.incident_id && <div className="text-[11px] text-accent">network incident</div>}</td>
                    <td className="td tnum">{indicatorValue(a.indicator_kind, a.observed)}</td>
                    <td className="td tnum text-muted">{indicatorValue(a.indicator_kind, a.expected)}</td>
                    <td className="td"><ScorePill score={a.score} /></td>
                    <td className="td">{a.flagged ? <CritBadge level={a.criticality} /> : <span className="text-xs text-muted">watch</span>}</td>
                    <td className="td tnum">{fmt.dzd(a.impact_dzd)}</td>
                    <td className="td text-xs text-muted">{a.owner}</td>
                    <td className="td"><Link className="whitespace-nowrap text-xs font-medium text-accent" to={`/anomaly/${a.merchant_id}/${a.date}`}>Explain →</Link></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  );
}
