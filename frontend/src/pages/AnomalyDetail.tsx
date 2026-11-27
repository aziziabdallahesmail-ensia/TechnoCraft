import { ArrowLeft, BadgeCheck, ChevronLeft, ChevronRight, Languages, MessageSquareText, Network, ShieldAlert } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { addDays } from "../App";
import { fmt, indicatorValue, useApi, useApp } from "../api";
import { ActivityChart, HourlyChart, Legend } from "../components/charts";
import { Card, CritBadge, ErrorBox, Loading, ScorePill, SignalTag } from "../components/ui";
import { WhyBanner, XaiPanels } from "../components/Xai";

const EVIDENCE_LABEL: Record<string, string> = {
  e_drop: "Drop (day)", w_drop: "Drop (multi-day)", e_surge: "Surge (day)", w_surge: "Surge (multi-day)", e_amount: "Value (day)",
  w_amount: "Value (multi-day)", e_dec: "Rejections", w_dec: "Rejections (multi-day)", e_sys: "Network incident", e_can: "Cancellations",
  e_ref: "Refunds", e_channel: "Channel mix", e_drift: "Gradual drift", e_iforest: "Isolation Forest",
};

export default function AnomalyDetail() {
  const { m, d } = useParams();
  const nav = useNavigate();
  const { meta, openAssistant } = useApp();
  const [lang, setLang] = useState<"en" | "fr">("en");
  const { data, error } = useApi(`/anomalies/${m}/${d}`);
  if (error) return <ErrorBox error={error} />;
  if (!data) return <Loading />;
  const f = data.facts;
  const t = lang === "en" ? f.text_en : f.text_fr;
  const kind = f.indicator_kind;
  const series = data.context_series.map((r: any) => ({
    ...r, observed: kind === "value" ? r.value : kind?.endsWith("rate") ? r.rejection_rate : r.n_tx,
    expected: kind === "value" ? r.expected_value : kind?.endsWith("rate") ? null : r.expected,
  }));
  const ev = Object.entries(data.evidence).filter(([, v]: any) => v > 0.3).sort((a: any, b: any) => b[1] - a[1]);
  const maxEv = Math.max(1, ...ev.map(([, v]: any) => v));

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <button className="btn" onClick={() => nav(-1)}><ArrowLeft size={14} /> Back</button>
        <div className="flex gap-2">
          <Link className="btn" to={`/anomaly/${m}/${addDays(d!, -1)}`}><ChevronLeft size={14} /> Previous day</Link>
          <Link className="btn" to={`/anomaly/${m}/${addDays(d!, 1)}`}>Next day <ChevronRight size={14} /></Link>
          <button className="btn" onClick={() => setLang(lang === "en" ? "fr" : "en")}><Languages size={14} /> {lang === "en" ? "Français" : "English"}</button>
          <button className="btn-primary" onClick={() => openAssistant(`Why was ${m} flagged on ${d}?`)}><MessageSquareText size={14} /> Ask</button>
        </div>
      </div>

      {/* headline */}
      <div className="card p-5">
        <div className="flex flex-wrap items-center gap-2 text-xs text-muted">
          <Link to={`/merchants/${m}`} className="font-semibold text-ink hover:text-accent">{m}</Link>
          <span>· {f.category}</span><span>· {fmt.dayLong(d!)}</span>
          {f.reference.holiday && <span className="rounded bg-warn/10 px-1.5 py-0.5 text-warn">Public holiday: {f.reference.holiday}</span>}
          {!f.flagged && <span className="rounded bg-raised px-1.5 py-0.5">not flagged (score below threshold {meta!.thresholds.open})</span>}
        </div>
        <h1 className="mt-2 text-lg font-semibold leading-snug">{t.headline}</h1>
        <div className="mt-3 flex flex-wrap items-center gap-4">
          <SignalTag signal={f.signal} label={f.signal_label} />
          {f.flagged && <CritBadge level={f.criticality} />}
          <span className="flex items-center gap-2 text-xs text-muted">Anomaly score <ScorePill score={f.anomaly_score} /></span>
          {f.episode && f.episode.length > 1 && <span className="text-xs text-muted">Episode {f.episode.episode_id}: day {f.episode.day_index}/{f.episode.length} ({f.episode.start} → {f.episode.end})</span>}
        </div>
      </div>

      <WhyBanner xai={data.xai} flagged={!!f.flagged} />

      <div className="grid gap-4 xl:grid-cols-3">
        {/* the explanation */}
        <Card className="xl:col-span-2" title={f.flagged ? "Why it was flagged" : "What the data shows (not flagged)"} subtitle="Generated from the computed facts on the right — no free text.">
          <div className="grid gap-3 sm:grid-cols-3">
            <div className="rounded-lg bg-raised p-3"><div className="text-xs text-muted">{lang === "en" ? f.indicator_en : f.indicator_fr}</div><div className="text-xl font-semibold">{indicatorValue(kind, f.observed)}</div><div className="text-xs text-muted">observed</div></div>
            <div className="rounded-lg bg-raised p-3"><div className="text-xs text-muted">Historical reference</div><div className="text-xl font-semibold text-muted">{indicatorValue(kind, f.expected)}</div><div className="text-xs text-muted">{f.reference.mode === "own_history" ? `median of last ${f.reference.days} normal days` : f.reference.mode.replace("_", " ")}</div></div>
            <div className="rounded-lg bg-raised p-3"><div className="text-xs text-muted">Estimated impact</div><div className="text-xl font-semibold">{fmt.dzd(f.impact_dzd)}</div><div className="text-xs text-muted">{f.impact_kind}</div></div>
          </div>
          <ul className="mt-4 space-y-1.5 text-sm">
            {t.details.map((x: string) => <li key={x} className="flex gap-2"><span className="mt-2 h-1 w-1 shrink-0 rounded-full bg-muted" />{x}</li>)}
          </ul>
          <div className="mt-4 rounded-lg border border-accent/30 bg-accent/5 p-3 text-sm"><div className="mb-0.5 text-xs font-semibold text-accent">Recommended action</div>{t.action}</div>
          {f.incident && (
            <Link to="/network" className="mt-3 flex items-center gap-2 rounded-lg border border-line p-3 text-sm hover:bg-raised">
              <Network size={16} className="text-accent" /> Part of network incident <b>{f.incident.incident_id}</b> — {f.incident.merchants_impacted} merchants, {f.incident.channel}, {String(f.incident.hour_start).padStart(2, "0")}:00–{String(f.incident.hour_end).padStart(2, "0")}:59 →
            </Link>
          )}
        </Card>

        <div className="space-y-4">
          <Card title="Contributing factors" subtitle="Share of the statistical evidence">
            {f.factors.length === 0 ? <div className="text-sm text-muted">No factor above significance.</div> : (
              <div className="space-y-2.5">
                {f.factors.map((x: any) => (
                  <div key={x.key}>
                    <div className="flex justify-between text-sm"><span>{lang === "en" ? x.label_en : x.label_fr}</span><span className="tnum font-medium">{Math.round(x.weight * 100)}%</span></div>
                    <div className="mt-1 h-1.5 rounded-full bg-raised"><div className="h-full rounded-full bg-accent" style={{ width: `${x.weight * 100}%` }} /></div>
                  </div>
                ))}
              </div>
            )}
          </Card>
          <Card title={<span className="flex items-center gap-1.5">{data.verification.all_ok ? <BadgeCheck size={16} className="text-good" /> : <ShieldAlert size={16} className="text-crit" />} Proof of grounding</span>}
            subtitle={`Numbers in the text recomputed independently from ${data.verification.records_used} raw records`}>
            <table className="w-full text-xs">
              <thead><tr><th className="text-left font-medium text-muted">Fact</th><th className="text-right font-medium text-muted">Claimed</th><th className="text-right font-medium text-muted">Recomputed</th><th /></tr></thead>
              <tbody>{Object.entries(data.verification.checks).map(([k, v]: any) => (
                <tr key={k} className="border-t border-line"><td className="py-1">{k.replace(/_/g, " ")}</td><td className="text-right tnum">{v.claimed.toLocaleString()}</td><td className="text-right tnum">{v.recomputed.toLocaleString()}</td><td className="pl-2">{v.ok ? <span className="text-good">✓</span> : <span className="text-crit">✗</span>}</td></tr>
              ))}</tbody>
            </table>
            <Link to={`/transactions?merchant=${m}&start=${d}&end=${d}`} className="mt-2 inline-block text-xs font-medium text-accent">See the transactions →</Link>
          </Card>
        </div>
      </div>

      <div className="grid gap-4 xl:grid-cols-2">
        <Card title={`${lang === "en" ? f.indicator_en : f.indicator_fr} — 3 weeks before, 1 week after`}
          right={<Legend items={[{ label: "Observed", color: "var(--c-series)" }, { label: "Expected", color: "var(--c-expected)", dashed: true }, { label: "Flagged", color: "var(--c-critical)", dot: true }]} />}>
          <ActivityChart data={series} y="observed" height={230} holidays={meta!.holidays}
            valueFmt={(v) => (kind === "value" ? fmt.dzd(v) : kind?.endsWith("rate") ? fmt.pct(v) : fmt.int(v))}
            yLabel={lang === "en" ? f.indicator_en : f.indicator_fr} onPick={(r) => nav(`/anomaly/${m}/${r.date}`)} />
        </Card>
        <Card title="Hour by hour on that day" subtitle="Stacked by status; dashed line = merchant's typical day"
          right={<Legend items={[{ label: "Accepted", color: "var(--c-series)", dot: true }, { label: "Rejected", color: "var(--c-critical)", dot: true }, { label: "Cancelled/refunded", color: "var(--c-series-2)", dot: true }]} />}>
          <HourlyChart byStatus={data.hourly.by_status} typical={data.hourly.typical} height={230} />
        </Card>
      </div>

      <XaiPanels xai={data.xai} threshold={meta!.thresholds.open} />

      <Card title="Statistical evidence by detector" subtitle="−log10(p-value): 2 ≈ 1-in-100 day, 5 ≈ 1-in-100 000 day. The final score fuses the strongest evidence with corroboration from other detectors.">
        <div className="grid gap-x-8 gap-y-2 sm:grid-cols-2">
          {ev.map(([k, v]: any) => (
            <div key={k} className="flex items-center gap-3 text-sm">
              <span className="w-44 shrink-0 text-muted">{EVIDENCE_LABEL[k] || k}</span>
              <div className="h-1.5 flex-1 rounded-full bg-raised"><div className="h-full rounded-full bg-accent" style={{ width: `${(v / maxEv) * 100}%` }} /></div>
              <span className="w-10 text-right tnum">{v.toFixed(1)}</span>
            </div>
          ))}
        </div>
      </Card>
    </div>
  );
}
