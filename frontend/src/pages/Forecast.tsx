import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Area, CartesianGrid, ComposedChart, Line, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { fmt, useApi, useApp } from "../api";
import { Legend } from "../components/charts";
import { Card, Loading, PageHeader, Stat } from "../components/ui";
import { ImportanceBars, Waterfall } from "../components/Xai";

export function ForecastChart({ fc, height = 280 }: { fc: any; height?: number }) {
  const rows = [
    ...fc.history.map((h: any) => ({ date: h.date, actual: h.actual })),
    ...fc.forecast.map((f: any) => ({ date: f.date, p50: f.p50, band: [f.p10, f.p90], alert: f.alert })),
  ];
  const last = fc.history[fc.history.length - 1];
  if (last) rows[fc.history.length - 1] = { ...rows[fc.history.length - 1], p50: last.actual, band: [last.actual, last.actual] };
  return (
    <>
      <ResponsiveContainer width="100%" height={height}>
        <ComposedChart data={rows} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
          <CartesianGrid vertical={false} />
          <XAxis dataKey="date" tickFormatter={fmt.day} stroke="var(--c-axis)" tickLine={false} minTickGap={20} />
          <YAxis stroke="var(--c-axis)" tickLine={false} width={50} tickFormatter={(v) => (v >= 1e6 ? `${(v / 1e6).toFixed(1)}M` : v >= 1e3 ? `${(v / 1e3).toFixed(0)}k` : v)} />
          <Area dataKey="band" stroke="none" fill="var(--c-band)" isAnimationActive={false} />
          <Line dataKey="actual" stroke="var(--c-series)" strokeWidth={2} dot={false} isAnimationActive={false} />
          <Line dataKey="p50" stroke="var(--c-series)" strokeDasharray="5 4" strokeWidth={2} dot={{ r: 3 }} isAnimationActive={false} />
          <Tooltip content={({ active, payload, label }: any) => active && payload?.length ? (
            <div className="rounded-lg border border-line bg-surface px-3 py-2 text-xs shadow-lg">
              <div className="font-semibold">{fmt.dayLong(label)}</div>
              {payload[0].payload.actual !== undefined && <div>Actual: <b>{fmt.int(payload[0].payload.actual)}</b></div>}
              {payload[0].payload.band && payload[0].payload.actual === undefined && <>
                <div>Forecast (P50): <b>{fmt.int(payload[0].payload.p50)}</b></div>
                <div className="text-muted">80% range: {fmt.int(payload[0].payload.band[0])} – {fmt.int(payload[0].payload.band[1])}</div>
                {payload[0].payload.alert && <div className="text-crit">{payload[0].payload.alert}</div>}
              </>}
            </div>) : null} />
        </ComposedChart>
      </ResponsiveContainer>
      <Legend items={[{ label: "Actual", color: "var(--c-series)" }, { label: "Forecast P50", color: "var(--c-series)", dashed: true }, { label: "80% interval", color: "var(--c-band)", dot: true }]} />
    </>
  );
}

export default function Forecast() {
  const { meta } = useApp();
  const [sp] = useSearchParams();
  const [merchant, setMerchant] = useState(sp.get("merchant") || "");
  const [target, setTarget] = useState("n_tx");
  const [day, setDay] = useState(0);
  const { data } = useApi("/forecast", { merchant, target });
  const alerts = useApi<any[]>("/forecast/alerts");
  const mt = data?.metrics || {};
  return (
    <div className="space-y-4">
      <PageHeader title="Look ahead — 7-day forecast" subtitle="Global LightGBM quantile model (P10/P50/P90), conformal-calibrated intervals, trained on normal days only and backtested on rolling origins."
        right={<div className="flex gap-2">
          <select className="input text-xs" value={merchant} onChange={(e) => setMerchant(e.target.value)} aria-label="Scope"><option value="">Whole network</option>{meta!.merchants.map((m) => <option key={m.id}>{m.id}</option>)}</select>
          <select className="input text-xs" value={target} onChange={(e) => setTarget(e.target.value)} aria-label="Target"><option value="n_tx">Transactions</option><option value="amt_acc">Accepted value</option></select>
        </div>} />
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat label="TEST error (WAPE)" value={fmt.pct(mt.wape_model)} hint={`naive same-weekday: ${fmt.pct(mt.wape_seasonal_naive)} · train backtest ${fmt.pct(mt.train_backtest?.wape_model)}`} />
        <Stat label="TEST improvement vs naive" value={fmt.pct(mt.improvement_vs_naive, 0)} hint={`${mt.points ?? ""} merchant-days, ${mt.date_from ?? ""} → ${mt.date_to ?? ""}`} />
        <Stat label="TEST 80% interval coverage" value={fmt.pct(mt.coverage80_calibrated, 0)} hint={`raw ${fmt.pct(mt.coverage80_raw, 0)} → conformal (margin fitted on train folds)`} />
        <Stat label="TEST network-level WAPE" value={fmt.pct(mt.network_wape_model)} hint={`naive ${fmt.pct(mt.network_wape_naive)}`} />
      </div>
      <Card title={`${merchant || "Network"} — ${target === "n_tx" ? "transactions" : "accepted value"}: last 4 weeks and next 7 days`} subtitle={`Forecast origin ${data?.origin || ""}`}>
        {data ? <ForecastChart fc={data} /> : <Loading />}
      </Card>
      {merchant && data?.forecast?.[day]?.shap && (() => {
        const p = data.forecast[day];
        const sh = p.shap;
        return (
          <Card title={`Why ${fmt.int(p.p50)} transactions on ${fmt.dayLong(p.date)}? — SHAP of this prediction`}
            subtitle={`${sh.formula}. Level ${sh.level}, model base ${sh.base}. Each bar = % change of the forecast caused by that feature.`}
            right={<div className="flex flex-wrap gap-1">{data.forecast.map((x: any, i: number) => <button key={x.date} onClick={() => setDay(i)} className={`rounded-md px-2 py-1 text-xs ${i === day ? "bg-accent text-white" : "text-muted hover:bg-raised"}`}>{fmt.day(x.date)}</button>)}</div>}>
            <Waterfall items={sh.items.slice(0, 8).map((it: any) => ({ label: it.label, value: it.effect_pct, sub: `value: ${it.value}` }))}
              total={sh.items.reduce((a: number, it: any) => a + it.effect_pct, 0)} max={Math.max(20, ...sh.items.map((it: any) => Math.abs(it.effect_pct) * 3))} unit="%" />
          </Card>
        );
      })()}
      {!merchant && <div className="text-xs text-muted">Select a merchant to see the SHAP explanation of each forecast day.</div>}
      <div className="grid gap-4 xl:grid-cols-2">
        <Card title="Look-ahead alerts" subtitle="Expected drop (P50 < 65% of usual level) or capacity peak (P90 > 180%)">
          {!alerts.data ? <Loading /> : alerts.data.length === 0 ? <div className="text-sm text-muted">No expected drop or capacity peak in the next 7 days — no public holiday ahead and no merchant trending out of range.</div> : (
            <ul className="space-y-1 text-sm">{alerts.data.map((a) => <li key={a.merchant_id + a.date}>{a.date} · <b>{a.merchant_id}</b> · {a.alert} (P50 {a.p50} vs usual {a.level})</li>)}</ul>
          )}
        </Card>
        <Card title="What drives the forecast — global" subtitle="Mean |SHAP| of the P50 model (exact TreeSHAP, LightGBM pred_contrib)">
          {data && <ImportanceBars items={Object.entries(data.importance).map(([k, v]) => ({ label: k, v })).sort((a: any, b: any) => b.v - a.v)} valueKey="v" fmtV={(v) => v.toFixed(3)} />}
        </Card>
      </div>
    </div>
  );
}
