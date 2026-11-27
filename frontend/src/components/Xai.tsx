import clsx from "clsx";
import { CheckCircle2, CircleSlash, GitBranch, Info } from "lucide-react";
import { Card } from "./ui";

/** Additive waterfall: base -> each contribution -> final value, with an optional threshold marker. */
export function Waterfall({ items, base = 0, total, max = 100, threshold, unit = "", fmtV = (v: number) => v.toFixed(1) }: {
  items: { label: string; value: number; sub?: string }[]; base?: number; total: number; max?: number; threshold?: number; unit?: string; fmtV?: (v: number) => string;
}) {
  let cum = base;
  const scale = (v: number) => `${Math.max(0, Math.min(100, (v / max) * 100))}%`;
  return (
    <div className="space-y-1.5">
      <div className="relative">
        {items.map((it) => {
          const start = cum;
          cum += it.value;
          const lo = Math.min(start, cum), hi = Math.max(start, cum);
          return (
            <div key={it.label} className="grid grid-cols-[minmax(150px,220px)_1fr_64px] items-center gap-3 py-1 text-sm">
              <div className="truncate" title={it.label}>{it.label}{it.sub && <div className="text-[11px] text-muted">{it.sub}</div>}</div>
              <div className="relative h-4 rounded bg-raised">
                <div className={clsx("absolute top-0 h-4 rounded", it.value >= 0 ? "bg-crit/80" : "bg-good/80")}
                  style={{ left: scale(lo), width: `calc(${scale(hi)} - ${scale(lo)})`, minWidth: 2 }} />
                {threshold !== undefined && <div className="absolute -top-0.5 h-5 border-l-2 border-dashed border-ink/50" style={{ left: scale(threshold) }} />}
              </div>
              <div className={clsx("text-right tnum font-medium", it.value >= 0 ? "text-crit" : "text-good")}>{it.value >= 0 ? "+" : ""}{fmtV(it.value)}{unit}</div>
            </div>
          );
        })}
      </div>
      <div className="grid grid-cols-[minmax(150px,220px)_1fr_64px] items-center gap-3 border-t border-line pt-2 text-sm font-semibold">
        <div>Total</div>
        <div className="relative h-4 rounded bg-raised">
          <div className="absolute top-0 h-4 rounded bg-accent" style={{ left: 0, width: scale(total) }} />
          {threshold !== undefined && <div className="absolute -top-0.5 h-5 border-l-2 border-dashed border-ink/60" style={{ left: scale(threshold) }}
            title={`threshold ${threshold}`} />}
        </div>
        <div className="text-right tnum">{fmtV(total)}{unit}</div>
      </div>
      {threshold !== undefined && <div className="text-[11px] text-muted">Dashed line = opening threshold ({threshold}). Red = pushes toward anomaly, green = pushes toward normal.</div>}
    </div>
  );
}

export function WhyBanner({ xai, flagged }: { xai: any; flagged: boolean }) {
  return (
    <div className={clsx("card flex items-start gap-3 p-4", flagged ? "border-crit/40" : "border-good/40")}>
      {flagged ? <CircleSlash className="mt-0.5 shrink-0 text-crit" size={20} /> : <CheckCircle2 className="mt-0.5 shrink-0 text-good" size={20} />}
      <div>
        <div className="text-sm font-semibold">{flagged ? "Why this is an anomaly" : "Why this is NOT an anomaly"}</div>
        <div className="mt-0.5 text-sm">{xai.why}</div>
        {xai.holiday_counterfactual && <div className="mt-1 text-xs text-muted">Counterfactual: {xai.holiday_counterfactual.text}</div>}
      </div>
    </div>
  );
}

export function XaiPanels({ xai, threshold }: { xai: any; threshold: number }) {
  const sh = xai.shapley;
  const eb = xai.expected_breakdown;
  return (
    <div className="space-y-4">
      <div className="grid gap-4 xl:grid-cols-2">
        <Card title="Score decomposition — exact Shapley values"
          subtitle={`Each detector's fair share of the ${sh.score.toFixed(1)}-point score (all 2^k coalitions, additivity error ${sh.additivity_error}). Baseline = a day with no evidence = 0.`}>
          {sh.contributions.length === 0 ? <div className="text-sm text-muted">No detector carries evidence on this day.</div> : (
            <Waterfall items={sh.contributions.map((c: any) => ({ label: c.label, value: c.contribution, sub: `evidence ${c.evidence.toFixed(2)} (−log10 p)` }))}
              total={sh.score} threshold={threshold} />
          )}
        </Card>
        <Card title={<span className="flex items-center gap-1.5"><GitBranch size={15} /> Decision trace</span>} subtitle="The exact rules that produced the yes / no">
          <ol className="space-y-2">
            {xai.decision_trace.map((t: any, i: number) => (
              <li key={i} className="flex gap-2 text-sm">
                <span className="mt-0.5 grid h-5 w-5 shrink-0 place-items-center rounded-full bg-raised text-[11px] font-semibold">{i + 1}</span>
                <span><span className="mr-1 rounded bg-raised px-1.5 py-0.5 text-[10px] font-semibold uppercase text-muted">{t.rule}</span>{t.text}</span>
              </li>
            ))}
          </ol>
          <div className="mt-4 border-t border-line pt-3">
            <div className="text-xs font-semibold uppercase tracking-wide text-muted">How "expected" was computed</div>
            <div className="mt-1 text-sm">Reference: {eb.reference}</div>
            <div className="mt-1 rounded-lg bg-raised p-2 font-mono text-xs">Transactions: {eb.transactions.formula}</div>
            <div className="mt-1 rounded-lg bg-raised p-2 font-mono text-xs">Value: {eb.value.formula}</div>
            <div className="mt-1 rounded-lg bg-raised p-2 font-mono text-xs">Rejection rate {(eb.rejection_rate.expected * 100).toFixed(1)}% = {eb.rejection_rate.formula}</div>
          </div>
        </Card>
      </div>
      <Card title="Normal range for this day — what would change the decision" subtitle="Counterfactual: the values at which each single-day test would reach the opening threshold">
        <div className="overflow-x-auto">
          <table className="w-full">
            <thead><tr className="border-b border-line"><th className="th">Indicator</th><th className="th">Observed</th><th className="th">Expected</th><th className="th">Normal range today</th><th className="th">Status</th><th className="th">Rule</th></tr></thead>
            <tbody>{xai.normal_ranges.map((r: any) => (
              <tr key={r.indicator} className="border-b border-line last:border-0">
                <td className="td font-medium">{r.indicator}</td><td className="td tnum">{Number(r.observed).toLocaleString()}</td>
                <td className="td tnum text-muted">{Number(r.expected).toLocaleString()}</td>
                <td className="td tnum">{Number(r.normal_from).toLocaleString()} – {r.normal_to === null ? "∞" : Number(r.normal_to).toLocaleString()}</td>
                <td className="td">{r.inside ? <span className="text-xs font-medium text-good">✓ inside</span> : <span className="text-xs font-medium text-crit">✗ outside</span>}</td>
                <td className="td text-xs text-muted">{r.rule}</td>
              </tr>))}</tbody>
          </table>
        </div>
        <div className="mt-2 flex items-start gap-1.5 text-[11px] text-muted"><Info size={12} className="mt-0.5 shrink-0" />{xai.ranges_note}</div>
      </Card>
      {xai.isolation_forest && (
        <Card title="Isolation Forest — SHAP explanation (TreeSHAP)"
          subtitle={`Why the atypical-profile model scored this day (evidence ${xai.isolation_forest.evidence}). SHAP explains the isolation path length: base ${xai.isolation_forest.base_path_length} → ${xai.isolation_forest.path_length}; a shorter path = easier to isolate = more atypical.`}>
          <Waterfall items={xai.isolation_forest.features.map((f: any) => ({ label: f.label, value: f.push_to_atypical, sub: `value ${f.value}` }))}
            total={xai.isolation_forest.features.reduce((a: number, f: any) => a + f.push_to_atypical, 0)}
            max={Math.max(1, xai.isolation_forest.features.reduce((a: number, f: any) => a + Math.abs(f.push_to_atypical), 0))} fmtV={(v) => v.toFixed(2)} />
          <div className="mt-1 text-[11px] text-muted">Red = feature makes the day easier to isolate (more atypical); green = makes it look ordinary.</div>
        </Card>
      )}
    </div>
  );
}

export function ImportanceBars({ items, labelKey = "label", valueKey, fmtV = (v: number) => v.toFixed(2) }: { items: any[]; labelKey?: string; valueKey: string; fmtV?: (v: number) => string }) {
  const max = Math.max(1e-9, ...items.map((i) => i[valueKey]));
  return (
    <div className="space-y-1.5">
      {items.map((i) => (
        <div key={i[labelKey]} className="flex items-center gap-2 text-xs">
          <span className="w-52 shrink-0 truncate" title={i[labelKey]}>{i[labelKey]}</span>
          <div className="h-1.5 flex-1 rounded-full bg-raised"><div className="h-full rounded-full bg-accent" style={{ width: `${(i[valueKey] / max) * 100}%` }} /></div>
          <span className="w-12 text-right tnum">{fmtV(i[valueKey])}</span>
        </div>
      ))}
    </div>
  );
}
