import { Network as NetIcon } from "lucide-react";
import { Link } from "react-router-dom";
import { fmt, useApi, useApp } from "../api";
import { SimpleBars } from "../components/charts";
import { Card, Empty, Loading, PageHeader } from "../components/ui";

function divColor(v: number) {
  // diverging blue <-> red around 1.0 (neutral gray midpoint)
  if (v === null || v === undefined) return "transparent";
  const d = Math.max(-1, Math.min(1, Math.log2(v)));
  if (Math.abs(d) < 0.15) return "var(--c-grid)";
  return d < 0 ? `rgba(220,60,61,${0.2 + 0.8 * Math.min(1, -d)})` : `rgba(37,125,224,${0.2 + 0.8 * Math.min(1, d)})`;
}
function seqRed(v: number | null) {
  if (v === null || v === undefined) return "transparent";
  return `rgba(220,60,61,${Math.min(1, 0.06 + v * 1.6)})`;
}

export default function NetworkPage() {
  const { filters, meta } = useApp();
  const { data } = useApi("/rootcause", { start: filters.start, end: filters.end });
  if (!data) return <Loading />;
  const cr = data.channel_rejection, cv = data.category_volume, hh = data.channel_hour_worst_day;
  return (
    <div className="space-y-6">
      <PageHeader title="Cross-merchant root cause" subtitle="Detects incidents shared by many merchants (channel, gateway, category) and separates them from calendar effects such as public holidays." />
      <Card title="Network incidents detected" subtitle="Beta-binomial test per channel-day + exact scan for the hour window">
        {data.systemic.length === 0 ? <Empty>No network incident in the period.</Empty> : data.systemic.map((s: any) => (
          <div key={s.incident_id} className="rounded-lg border border-line p-4">
            <div className="flex flex-wrap items-center gap-2"><NetIcon size={16} className="text-accent" /><b>{s.incident_id}</b><span className="text-xs text-muted">{fmt.dayLong(s.date)} · evidence {s.network_evidence} (−log10 p)</span></div>
            <p className="mt-2 text-sm">{s.root_cause_hypothesis}</p>
            {s.kind === "CHANNEL_REJECTIONS" && (
              <>
                <div className="mt-3 grid gap-3 sm:grid-cols-4 text-sm">
                  <div className="rounded-lg bg-raised p-2"><div className="text-xs text-muted">Window</div><b>{String(s.hour_start).padStart(2, "0")}:00–{String(s.hour_end).padStart(2, "0")}:59</b></div>
                  <div className="rounded-lg bg-raised p-2"><div className="text-xs text-muted">Rejected in window</div><b>{fmt.pct(s.rate_in_window, 0)}</b> <span className="text-xs text-muted">({s.declined_in_window}/{s.tx_in_window})</span></div>
                  <div className="rounded-lg bg-raised p-2"><div className="text-xs text-muted">Outside window / usual</div><b>{fmt.pct(s.rate_outside_window)}</b> / {fmt.pct(s.baseline_rate)}</div>
                  <div className="rounded-lg bg-raised p-2"><div className="text-xs text-muted">Merchants impacted</div><b>{s.merchants_impacted}</b> <span className="text-xs text-muted">of {s.merchants_with_traffic} with traffic</span></div>
                </div>
                <div className="mt-3">
                  <div className="mb-1 text-xs text-muted">Rejected payments per hour on {s.channel}</div>
                  <SimpleBars data={s.hourly.declined.map((v: number, h: number) => ({ hour: `${h}h`, rejected: v }))} x="hour" y="rejected" color="var(--c-critical)" height={150} />
                </div>
                <div className="mt-2 flex flex-wrap gap-1.5">
                  {s.members.filter((m: any) => m.impacted).map((m: any) => (
                    <Link key={m.merchant_id} to={`/anomaly/${m.merchant_id}/${s.date}`} className="rounded-md border border-line px-2 py-1 text-xs hover:bg-raised">{m.merchant_id} <span className="text-muted">{m.declined_in_window}/{m.tx_in_window}</span></Link>
                  ))}
                </div>
              </>
            )}
          </div>
        ))}
      </Card>
      <div className="grid gap-6 xl:grid-cols-2">
        <Card title="Rejection rate — channel × day" subtitle="Darker red = higher rejection rate. A full vertical stripe = network-wide; a single cell = local.">
          <Grid rows={cr.channels} cols={cr.dates} values={cr.channels.map((_: any, i: number) => cr.values.map((r: any) => r[i]))} color={seqRed} fmtV={(v) => fmt.pct(v)} holidays={meta!.holidays} />
        </Card>
        <Card title="Activity vs usual — category × day" subtitle="Red = below usual, blue = above. Calendar effects (holidays) hit some categories only.">
          <Grid rows={cv.categories} cols={cv.dates} values={cv.categories.map((_: any, i: number) => cv.values.map((r: any) => r[i]))} color={divColor} fmtV={(v) => `${Math.round(v * 100)}%`} holidays={meta!.holidays} />
        </Card>
      </div>
      {hh && (
        <Card title={`Rejection rate — channel × hour on the worst day (${hh.date})`} subtitle="Localises an incident in time and channel">
          <Grid rows={hh.channels} cols={Array.from({ length: 24 }, (_, h) => `${h}h`)} values={hh.values} color={seqRed} fmtV={(v) => fmt.pct(v)} />
        </Card>
      )}
      <Card title="Merchants in anomaly on the same day" subtitle="Spikes indicate shared causes">
        <SimpleBars data={data.simultaneous_anomalies} x="date" y="merchants" height={160} />
      </Card>
    </div>
  );
}

function Grid({ rows, cols, values, color, fmtV, holidays = {} }: { rows: string[]; cols: string[]; values: (number | null)[][]; color: (v: any) => string; fmtV: (v: number) => string; holidays?: Record<string, string> }) {
  return (
    <div className="overflow-x-auto">
      <table className="border-separate" style={{ borderSpacing: 2 }}>
        <thead><tr><th />{cols.map((c, i) => <th key={c} className={`text-[9px] font-normal ${holidays[c] ? "text-warn font-semibold" : "text-muted"}`}>{c.length === 10 ? (i % 4 === 0 || holidays[c] ? c.slice(8) : "") : (i % 3 === 0 ? c : "")}</th>)}</tr></thead>
        <tbody>{rows.map((r, i) => (
          <tr key={r}><td className="max-w-[150px] truncate pr-2 text-[11px] text-muted">{r}</td>
            {values[i].map((v, j) => <td key={j} title={`${r} · ${cols[j]}: ${v === null ? "—" : fmtV(v)}`} className="h-4 min-w-[12px] rounded-[2px]" style={{ background: color(v) }} />)}
          </tr>))}</tbody>
      </table>
    </div>
  );
}
