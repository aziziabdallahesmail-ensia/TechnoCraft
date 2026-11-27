import { CartesianGrid, Line, LineChart, ReferenceDot, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { fmt, useApi } from "../api";
import { Card, Loading, PageHeader, Stat } from "../components/ui";
import { ImportanceBars } from "../components/Xai";

export default function ModelLab() {
  const { data } = useApi("/model");
  if (!data) return <Loading />;
  const ev = data.evaluation;
  const tm = ev?.train_metrics;
  return (
    <div className="space-y-6">
      <PageHeader title="Model lab — how the engine works and how well"
        subtitle="Validation on y_train, rejected alternatives, ablations, data cleaning and the reproducible submission." />
      <Card title="Detection pipeline">
        <ol className="grid gap-2 text-sm md:grid-cols-5">
          {[
            ["1 · Baseline", "Per-merchant robust median of the last 28 normal days, weekday factors per category, holiday factor measured on peers, cold-start shrinkage for new merchants."],
            ["2 · Evidence", "Negative-binomial (activity), beta-binomial (rejections, cancellations, refunds — also per channel), log-normal (value & ticket), G-test (channel mix), drift test. Single-day and 2–4-day windows."],
            ["3 · Network layer", "Channel-day rejection test + exact hour-window scan finds incidents shared by many merchants and lends them a prior."],
            ["4 · Fusion", "Strongest evidence + corroboration + Isolation Forest (atypical profile) → score 0–100 = 100·(1−e^(−E/5))."],
            ["5 · Decision", `Hysteresis: open at ${data.meta.thresholds.open} (p≈2.5e-5), extend adjacent days at ${data.meta.thresholds.extend}; stricter for new merchants. Episodes, type, criticality, explanation.`],
          ].map(([t, d]) => <li key={t} className="rounded-lg bg-raised p-3"><div className="font-semibold">{t}</div><div className="mt-1 text-xs text-muted">{d}</div></li>)}
        </ol>
      </Card>
      {data.holdout && <HoldoutCard h={data.holdout} />}
      {data.xai && (
        <Card title="Explainability — nothing is a black box" subtitle="Global view; every single prediction is also explained on its own page (Shapley waterfall, decision trace, normal ranges, SHAP).">
          <div className="grid gap-6 lg:grid-cols-3">
            <div>
              <div className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted">Detectors — mean Shapley contribution to flagged scores</div>
              <ImportanceBars items={data.xai.detector_importance} valueKey="mean_contribution" fmtV={(v) => v.toFixed(1)} />
            </div>
            <div>
              <div className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted">Isolation Forest — mean |SHAP| (TreeSHAP)</div>
              {data.xai.iforest_importance ? <ImportanceBars items={data.xai.iforest_importance} valueKey="mean_abs" fmtV={(v) => v.toFixed(2)} /> : <div className="text-sm text-muted">shap not installed</div>}
            </div>
            <div>
              <div className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted">Forecast (E1) — mean |SHAP|</div>
              <ImportanceBars items={data.xai.forecast_importance} valueKey="mean_abs" fmtV={(v) => v.toFixed(3)} />
            </div>
          </div>
        </Card>
      )}
      {!ev ? <Card><div className="text-sm text-muted">Run <code>python -m technocraft_backend.ml.pipeline.evaluation</code> (in backend/, with requirements-ml.txt) to populate validation results.</div></Card> : (
        <>
          <div className="grid grid-cols-2 gap-4 lg:grid-cols-6">
            <Stat label="TRAIN precision" value={tm.precision.toFixed(2)} /><Stat label="TRAIN recall" value={tm.recall.toFixed(2)} />
            <Stat label="TRAIN F1" value={tm.f1.toFixed(2)} /><Stat label="TRAIN PR-AUC" value={tm.pr_auc.toFixed(2)} />
            <Stat label="TRAIN episode precision" value={tm.episode_precision.toFixed(2)} hint="cap below 0.40" /><Stat label="TRAIN false-positive rate" value={fmt.pct(tm.false_positive_rate, 2)} />
          </div>
          <div className="grid gap-6 xl:grid-cols-2">
            <Card title="Precision–recall curve (TRAIN, y_train)" subtitle={`Merchant-grouped 5-fold CV of the threshold: P ${ev.grouped_cv_threshold.pooled_precision} · R ${ev.grouped_cv_threshold.pooled_recall} · F1 ${ev.grouped_cv_threshold.pooled_f1}`}>
              <ResponsiveContainer width="100%" height={240}>
                <LineChart data={[...ev.pr_curve].sort((a: any, b: any) => a.recall - b.recall)} margin={{ top: 8, right: 12, left: 0, bottom: 4 }}>
                  <CartesianGrid vertical={false} />
                  <XAxis dataKey="recall" type="number" domain={[0, 1]} stroke="var(--c-axis)" tickLine={false} label={{ value: "Recall", position: "insideBottomRight", offset: -2, fontSize: 11 }} />
                  <YAxis domain={[0, 1]} stroke="var(--c-axis)" tickLine={false} width={34} />
                  <Line dataKey="precision" stroke="var(--c-series)" strokeWidth={2} dot={false} type="stepAfter" isAnimationActive={false} />
                  <ReferenceDot x={tm.recall} y={tm.precision} r={6} fill="var(--c-critical)" stroke="var(--c-surface)" strokeWidth={2} label={{ value: "operating point", position: "left", fontSize: 11 }} />
                  <Tooltip formatter={(v: any) => Number(v).toFixed(3)} labelFormatter={(l) => `Recall ${Number(l).toFixed(3)}`} />
                </LineChart>
              </ResponsiveContainer>
            </Card>
            <Card title="Recall by anomaly type (TRAIN)" pad={false}>
              <table className="w-full"><thead><tr className="border-b border-line"><th className="th">Type</th><th className="th">Days</th><th className="th">Detected</th><th className="th">Recall</th><th className="th">Median score</th></tr></thead>
                <tbody>{Object.entries(ev.recall_by_type).map(([k, v]: any) => <tr key={k} className="border-b border-line last:border-0"><td className="td">{k}</td><td className="td tnum">{v.days}</td><td className="td tnum">{v.detected}</td><td className="td tnum">{v.recall}</td><td className="td tnum">{v.median_score}</td></tr>)}</tbody></table>
            </Card>
          </div>
          <Card title="Alternatives tried and rejected (TRAIN view)" subtitle="See the TEST table above for held-out results." pad={false}>
            <div className="overflow-x-auto"><table className="w-full">
              <thead><tr className="border-b border-line"><th className="th">Approach</th><th className="th">Precision</th><th className="th">Recall</th><th className="th">F1</th><th className="th">PR-AUC</th><th className="th">Episode precision</th><th className="th">Flags on 1 Nov holiday</th></tr></thead>
              <tbody>
                <tr className="border-b border-line bg-accent/5 font-medium"><td className="td">Chosen: evidence engine + network layer + IF + hysteresis</td><td className="td tnum">{tm.precision}</td><td className="td tnum">{tm.recall}</td><td className="td tnum">{tm.f1}</td><td className="td tnum">{tm.pr_auc}</td><td className="td tnum">{tm.episode_precision}</td><td className="td tnum">{ev.test_traps.merchants_flagged_on_holiday}</td></tr>
                {Object.entries(ev.alternatives).map(([k, v]: any) => (
                  <tr key={k} className="border-b border-line last:border-0"><td className="td">{v.description}</td><td className="td tnum">{v.train.precision}</td><td className="td tnum">{v.train.recall}</td><td className="td tnum">{v.train.f1}</td><td className="td tnum">{v.train.pr_auc}</td><td className="td tnum">{v.train.episode_precision}</td><td className="td tnum">{v.test_traps.merchants_flagged_on_holiday}</td></tr>
                ))}
              </tbody></table></div>
          </Card>
          <div className="grid gap-6 xl:grid-cols-2">
            <Card title="Ablations — what each component buys" pad={false}>
              <table className="w-full"><thead><tr className="border-b border-line"><th className="th">Without…</th><th className="th">Recall</th><th className="th">F1</th><th className="th">Holiday max score</th><th className="th">Test flags</th></tr></thead>
                <tbody>{Object.entries(ev.ablations).map(([k, v]: any) => <tr key={k} className="border-b border-line last:border-0"><td className="td">{k.replace(/^no_/, "").replace(/_/g, " ")}</td><td className="td tnum">{v.train.recall}</td><td className="td tnum">{v.train.f1}</td><td className="td tnum">{v.test_traps.holiday_max_score ?? "—"}</td><td className="td tnum">{v.test_traps.test_flagged_days}</td></tr>)}</tbody></table>
            </Card>
            <Card title="Threshold trade-off" pad={false} subtitle="Opening threshold vs training metrics and test volume">
              <table className="w-full"><thead><tr className="border-b border-line"><th className="th">Open at</th><th className="th">Precision</th><th className="th">Recall</th><th className="th">Ep. precision</th><th className="th">Test episodes</th></tr></thead>
                <tbody>{ev.threshold_sweep.map((s: any) => <tr key={s.open_threshold} className={`border-b border-line last:border-0 ${s.open_threshold === data.meta.thresholds.open ? "bg-accent/5 font-medium" : ""}`}><td className="td tnum">{s.open_threshold}</td><td className="td tnum">{s.precision}</td><td className="td tnum">{s.recall}</td><td className="td tnum">{s.episode_precision}</td><td className="td tnum">{s.test_episodes}</td></tr>)}</tbody></table>
            </Card>
          </div>
          <Card title="Honest blind spots"><ul className="list-disc space-y-1 pl-5 text-sm">{ev.blind_spots.map((b: string) => <li key={b}>{b}</li>)}</ul></Card>
        </>
      )}
      <div className="grid gap-6 xl:grid-cols-2">
        <Card title="Data cleaning report" pad={false}>
          {data.cleaning.map((r: any) => (
            <div key={r.source} className="border-b border-line last:border-0">
              <div className="px-4 py-2 text-xs font-semibold uppercase text-muted">{r.source}: {fmt.int(r.rows_raw)} raw → {fmt.int(r.rows_clean)} clean</div>
              <table className="w-full"><tbody>{r.steps.map((s: any) => <tr key={s.step} className="border-t border-line"><td className="td text-xs">{s.step.replace(/_/g, " ")}</td><td className="td text-xs tnum">{s.rows_affected}</td><td className="td text-xs text-muted">{s.action}</td></tr>)}</tbody></table>
            </div>
          ))}
        </Card>
        <Card title="Reproducible submission">
          <div className="space-y-1 text-sm">
            <div>File: <code className="text-xs">{data.meta.submission?.path}</code></div>
            <div>Rows: <b>{data.meta.submission?.rows}</b> · flagged: <b>{data.meta.submission?.flagged}</b></div>
            <div className="break-all">SHA-256: <code className="text-xs">{data.meta.submission?.sha256}</code></div>
            <div className="text-xs text-muted">Generated by the AI engine from X_test_transactions.csv (backend/outputs/y_pred_anomalies.csv, insights exported {data.meta.built_at}); deterministic seeds — re-running reproduces the same hash.</div>
          </div>
        </Card>
      </div>
    </div>
  );
}

const COLS: [string, string][] = [["accuracy", "Accuracy"], ["balanced_accuracy", "Bal. acc."], ["precision", "Precision"], ["recall", "Recall"],
  ["f1", "F1"], ["false_positive_rate", "FPR"], ["pr_auc", "PR-AUC"], ["roc_auc", "ROC-AUC"], ["episode_precision", "Ep. prec."], ["episode_recall", "Ep. recall"]];

function MetricTable({ h, part, which }: { h: any; part: string; which: string }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full">
        <thead><tr className="border-b border-line"><th className="th">Algorithm</th>{COLS.map(([, l]) => <th key={l} className="th">{l}</th>)}</tr></thead>
        <tbody>{Object.entries(h.algorithms).map(([k, name]: any) => {
          const m = h[part].results[k][which];
          return (
            <tr key={k} className={`border-b border-line last:border-0 ${k === "engine" ? "bg-accent/5 font-medium" : ""}`}>
              <td className="td text-xs">{name}</td>
              {COLS.map(([c]) => <td key={c} className="td tnum text-xs">{m[c] === undefined || m[c] === null ? "—" : Number(m[c]).toFixed(c === "false_positive_rate" ? 4 : 3)}</td>)}
            </tr>
          );
        })}</tbody>
      </table>
    </div>
  );
}

function HoldoutCard({ h }: { h: any }) {
  const A = h.holdout_70_30, B = h.cv5_out_of_fold;
  return (
    <Card title="TEST metrics — held-out merchants, labels hidden"
      subtitle="Thresholds, weekday factors, dispersion, Isolation Forest and supervised models are learned on training merchants only, then applied to merchants whose labels were never seen.">
      <div className="space-y-5">
        <div>
          <div className="mb-1 text-sm font-semibold">A) 5-fold stratified merchant cross-validation — out-of-fold TEST metrics (all 1,890 labelled days)</div>
          <MetricTable h={h} part="cv5_out_of_fold" which="test_oof" />
          <div className="mt-1 text-[11px] text-muted">F1 per fold (chosen engine): {B.results.engine.f1_per_fold.join(" · ")} — mean {B.results.engine.f1_mean} ± {B.results.engine.f1_std}</div>
        </div>
        <div>
          <div className="mb-1 text-sm font-semibold">B) Fixed 70/30 split — TEST set: {A.n_test_merchants} merchants, {A.test_rows} days, {A.test_anomalous_days} anomalous days, {A.test_episodes} episodes</div>
          <MetricTable h={h} part="holdout_70_30" which="test" />
          <details className="mt-2 text-xs"><summary className="cursor-pointer text-muted">Same split — TRAIN metrics (to compare and see over-fitting)</summary><div className="mt-2"><MetricTable h={h} part="holdout_70_30" which="train" /></div></details>
        </div>
        <div className="text-[11px] text-muted">Accuracy is dominated by the ~98% normal days (always answering "normal" already scores ~0.98); F1, PR-AUC, balanced accuracy and episode metrics are the meaningful ones.</div>
      </div>
    </Card>
  );
}
