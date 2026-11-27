import { Lock } from "lucide-react";
import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { fmt, useApi, useApp } from "../api";
import { Card, Loading, PageHeader } from "../components/ui";

export default function Transactions() {
  const { filters, meta } = useApp();
  const [sp] = useSearchParams();
  const [merchant, setMerchant] = useState(sp.get("merchant") || "");
  const [status, setStatus] = useState("");
  const [page, setPage] = useState(1);
  const start = sp.get("start") || filters.start;
  const end = sp.get("end") || filters.end;
  const { data, loading } = useApi("/transactions", { page, size: 50, start, end, merchant, status, channel: filters.channel, category: filters.category });
  const pages = data ? Math.max(1, Math.ceil(data.total / 50)) : 1;
  return (
    <div>
      <PageHeader title="Transaction records" subtitle={`${start} → ${end} · cleaned records (duplicates removed, data-quality flags shown)`}
        right={<span className="inline-flex items-center gap-1.5 rounded-lg bg-raised px-2.5 py-1 text-xs text-muted"><Lock size={13} /> Card numbers never leave the server — pseudonymous card reference only</span>} />
      <div className="mb-3 flex flex-wrap gap-2">
        <select className="input text-xs" value={merchant} onChange={(e) => { setMerchant(e.target.value); setPage(1); }} aria-label="Merchant">
          <option value="">All merchants</option>{meta!.merchants.map((m) => <option key={m.id} value={m.id}>{m.id} · {m.category}</option>)}
        </select>
        <select className="input text-xs" value={status} onChange={(e) => { setStatus(e.target.value); setPage(1); }} aria-label="Status">
          <option value="">All statuses</option>{meta!.statuses.map((s) => <option key={s}>{s}</option>)}
        </select>
      </div>
      <Card pad={false}>
        {loading && !data ? <Loading /> : (
          <>
            <div className="overflow-x-auto">
              <table className="w-full">
                <thead><tr className="border-b border-line"><th className="th">Time</th><th className="th">Merchant</th><th className="th">Channel</th><th className="th">Status</th><th className="th text-right">Amount</th><th className="th">Card ref.</th><th className="th">Data quality</th></tr></thead>
                <tbody>{data.rows.map((r: any) => (
                  <tr key={r.tx_id} className="border-b border-line last:border-0">
                    <td className="td tnum whitespace-nowrap">{r.timestamp}</td><td className="td">{r.merchant_id}<div className="text-[11px] text-muted">{r.category}</div></td>
                    <td className="td text-xs">{r.channel}</td>
                    <td className="td"><span className={`text-xs font-medium ${r.status === "Declined" ? "text-crit" : r.status === "Accepted" ? "text-good" : "text-warn"}`}>{r.status}</span></td>
                    <td className="td text-right tnum">{r.amount === null ? "—" : r.amount.toLocaleString("fr-DZ", { minimumFractionDigits: 2 })}</td>
                    <td className="td font-mono text-xs text-muted">{r.card_ref}</td>
                    <td className="td text-xs text-warn">{r.quality || ""}</td>
                  </tr>))}</tbody>
              </table>
            </div>
            <div className="flex items-center justify-between border-t border-line px-4 py-2 text-xs text-muted">
              <span>{fmt.int(data.total)} records</span>
              <div className="flex items-center gap-2">
                <button className="btn" disabled={page <= 1} onClick={() => setPage(page - 1)}>Prev</button>
                <span className="tnum">{page} / {pages}</span>
                <button className="btn" disabled={page >= pages} onClick={() => setPage(page + 1)}>Next</button>
              </div>
            </div>
          </>
        )}
      </Card>
    </div>
  );
}
