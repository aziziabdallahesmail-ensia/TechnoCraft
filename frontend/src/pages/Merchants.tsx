import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { fmt, useApi, useApp } from "../api";
import { Sparkline } from "../components/charts";
import { Card, HealthRing, Loading, PageHeader, SignalTag, StatusBadge } from "../components/ui";

export default function Merchants() {
  const { filters, meta } = useApp();
  const { data } = useApi<any[]>("/merchants", { as_of: filters.end });
  const [q, setQ] = useState("");
  const [sort, setSort] = useState("health");
  const rows = useMemo(() => {
    let r = (data || []).filter((x) => (!filters.category || x.category === filters.category) && (!q || x.merchant_id.toLowerCase().includes(q.toLowerCase())));
    r = [...r].sort((a, b) => sort === "health" ? a.health - b.health : sort === "value" ? b.value_total - a.value_total : b.anomaly_days_total - a.anomaly_days_total);
    return r;
  }, [data, q, sort, filters.category]);
  return (
    <div>
      <PageHeader title="Merchants" subtitle={`Health as of ${filters.end} — lowest first. Health = recent statistical evidence, 100 = fully normal.`}
        right={<div className="flex gap-2">
          <input className="input text-xs" placeholder="Search MER-…" value={q} onChange={(e) => setQ(e.target.value)} />
          <select className="input text-xs" value={sort} onChange={(e) => setSort(e.target.value)} aria-label="Sort">
            <option value="health">Sort: health</option><option value="value">Sort: value</option><option value="anoms">Sort: anomaly days</option>
          </select></div>} />
      <Card pad={false}>
        {!data ? <Loading /> : (
          <div className="overflow-x-auto">
            <table className="w-full">
              <thead><tr className="border-b border-line">
                <th className="th">Merchant</th><th className="th">Health</th><th className="th">Status</th><th className="th">Last 14 days (vs expected)</th>
                <th className="th">Avg tx/day</th><th className="th">Rejection</th><th className="th">Accepted value</th><th className="th">Anomaly days (7d / all)</th>
              </tr></thead>
              <tbody>
                {rows.map((m) => (
                  <tr key={m.merchant_id} className="border-b border-line last:border-0 hover:bg-raised">
                    <td className="td"><Link to={`/merchants/${m.merchant_id}`} className="font-medium hover:text-accent">{m.merchant_id}</Link>
                      <div className="text-[11px] text-muted">{m.category}{m.is_new && <span className="ml-1 rounded bg-accent/10 px-1 text-accent">new · since {m.onboarded}</span>}</div></td>
                    <td className="td"><HealthRing value={m.health} size={38} /></td>
                    <td className="td"><StatusBadge status={m.status} />{m.last_signal && <div className="mt-1 text-[11px]"><SignalTag signal={m.last_signal} label={meta!.signals[m.last_signal]?.label} /></div>}</td>
                    <td className="td"><Sparkline values={m.spark} expected={m.spark_expected} /></td>
                    <td className="td tnum">{m.avg_daily_tx}</td>
                    <td className="td tnum">{fmt.pct(m.rejection_rate)}</td>
                    <td className="td tnum">{fmt.dzd(m.value_total)}</td>
                    <td className="td tnum">{m.anomaly_days_7d} / {m.anomaly_days_total}</td>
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
