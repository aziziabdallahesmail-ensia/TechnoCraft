import { CornerDownLeft, ShieldCheck } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { post } from "../api";

type Msg = { role: "user" | "bot"; text: string; data?: any };

const SUGGESTIONS = [
  "What should I handle first?",
  "Pourquoi MER-2729 le 3 nov ?",
  "Rejection rate on e-commerce on 5 Nov",
  "wach kayen mochkil lyoum?",
  "What happened on the holiday?",
  "Forecast for next week",
  "Merchants at risk",
];

export default function AssistantPanel({ initial }: { initial?: string }) {
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  const end = useRef<HTMLDivElement>(null);

  const ask = async (question: string) => {
    if (!question.trim()) return;
    setMsgs((m) => [...m, { role: "user", text: question }]);
    setQ("");
    setBusy(true);
    try {
      const a = await post("/ask", { question });
      setMsgs((m) => [...m, { role: "bot", text: a.answer, data: a }]);
    } catch (e) {
      setMsgs((m) => [...m, { role: "bot", text: `Error: ${e}` }]);
    } finally {
      setBusy(false);
    }
  };
  useEffect(() => { if (initial) ask(initial); /* eslint-disable-next-line */ }, [initial]);
  useEffect(() => end.current?.scrollIntoView({ behavior: "smooth" }), [msgs]);

  return (
    <>
      <div className="flex-1 space-y-3 overflow-y-auto p-4">
        {msgs.length === 0 && (
          <div className="space-y-3">
            <div className="flex items-start gap-2 rounded-lg bg-raised p-3 text-xs text-muted">
              <ShieldCheck size={16} className="mt-0.5 shrink-0 text-good" />
              Read-only analyst. Every answer is built from the platform's computed metrics and shows its evidence. No data leaves the server; card data is never accessible.
            </div>
            <div className="flex flex-wrap gap-1.5">
              {SUGGESTIONS.map((s) => <button key={s} className="rounded-full border border-line px-2.5 py-1 text-xs hover:bg-raised" onClick={() => ask(s)}>{s}</button>)}
            </div>
          </div>
        )}
        {msgs.map((m, i) => m.role === "user" ? (
          <div key={i} className="ml-10 rounded-xl rounded-br-sm bg-accent px-3 py-2 text-sm text-white">{m.text}</div>
        ) : (
          <div key={i} className="mr-6 space-y-2 rounded-xl rounded-bl-sm border border-line bg-raised/60 px-3 py-2.5 text-sm">
            <div className={m.data?.refused ? "text-muted" : ""}>{m.text}</div>
            {m.data?.table && (
              <div className="overflow-x-auto rounded-md border border-line bg-surface">
                <table className="w-full text-xs">
                  <thead><tr>{m.data.table.columns.map((c: string) => <th key={c} className="px-2 py-1 text-left font-medium text-muted">{c}</th>)}</tr></thead>
                  <tbody>{m.data.table.rows.map((r: any[], j: number) => <tr key={j} className="border-t border-line">{r.map((v, k) => <td key={k} className="px-2 py-1 tnum">{typeof v === "number" ? (Math.abs(v) < 1 && v !== 0 ? v.toFixed(3) : v.toLocaleString()) : String(v ?? "—")}</td>)}</tr>)}</tbody>
                </table>
              </div>
            )}
            {m.data?.evidence?.length > 0 && (
              <details className="text-xs text-muted">
                <summary className="cursor-pointer select-none">Evidence ({m.data.evidence.length})</summary>
                <ul className="mt-1 space-y-0.5">
                  {m.data.evidence.map((e: any, j: number) => <li key={j} className="tnum">{e.label}: <b className="text-ink">{String(e.value)}</b> <span className="opacity-70">· {e.source}</span></li>)}
                </ul>
              </details>
            )}
            {m.data?.links?.map((l: any) => <Link key={l.route} to={l.route} className="mr-2 text-xs font-medium text-accent hover:underline">{l.label} →</Link>)}
            {m.data && <div className="text-[10px] text-muted">intent: {m.data.intent} · language: {m.data.lang}</div>}
          </div>
        ))}
        {busy && <div className="text-xs text-muted">Computing…</div>}
        <div ref={end} />
      </div>
      <form className="flex gap-2 border-t border-line p-3" onSubmit={(e) => { e.preventDefault(); ask(q); }}>
        <input className="input flex-1" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Ask in English, Français or Darija…" />
        <button className="btn-primary" disabled={busy}><CornerDownLeft size={15} /></button>
      </form>
    </>
  );
}
