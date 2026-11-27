import clsx from "clsx";
import {
  Activity, BrainCircuit, CalendarClock, LayoutDashboard, ListChecks, MessageSquareText, Moon, Network, Receipt, Siren, Store, Sun, TrendingUp, X,
} from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { NavLink, Route, Routes, useLocation } from "react-router-dom";
import { AppCtx, Filters, get, Meta } from "./api";
import AssistantPanel from "./components/Assistant";
import { Loading } from "./components/ui";
import AnomalyDetail from "./pages/AnomalyDetail";
import Anomalies from "./pages/Anomalies";
import Brief from "./pages/Brief";
import Forecast from "./pages/Forecast";
import MerchantDetail from "./pages/MerchantDetail";
import Merchants from "./pages/Merchants";
import ModelLab from "./pages/ModelLab";
import NetworkPage from "./pages/Network";
import Overview from "./pages/Overview";
import Transactions from "./pages/Transactions";
import Triage from "./pages/Triage";

const NAV = [
  { to: "/", label: "Overview", icon: LayoutDashboard, end: true },
  { to: "/triage", label: "Triage queue", icon: Siren },
  { to: "/anomalies", label: "Anomalies", icon: ListChecks },
  { to: "/merchants", label: "Merchants", icon: Store },
  { to: "/transactions", label: "Transactions", icon: Receipt },
  { to: "/network", label: "Root cause", icon: Network },
  { to: "/forecast", label: "Look ahead", icon: TrendingUp },
  { to: "/model", label: "Model lab", icon: BrainCircuit },
];

function FilterBar({ meta, filters, setFilters }: { meta: Meta; filters: Filters; setFilters: (f: Filters) => void }) {
  const presets = [
    { k: "all", label: "All data", start: meta.first_date, end: meta.last_date },
    { k: "test", label: "Test period", start: addDays(meta.train_end, 1), end: meta.last_date },
    { k: "14", label: "Last 14 days", start: addDays(meta.last_date, -13), end: meta.last_date },
    { k: "7", label: "Last 7 days", start: addDays(meta.last_date, -6), end: meta.last_date },
  ];
  return (
    <div className="flex flex-wrap items-center gap-2">
      <div className="flex rounded-lg border border-line bg-surface p-0.5">
        {presets.map((p) => (
          <button key={p.k} onClick={() => setFilters({ ...filters, start: p.start, end: p.end })}
            className={clsx("rounded-md px-2.5 py-1 text-xs font-medium",
              filters.start === p.start && filters.end === p.end ? "bg-accent text-white" : "text-muted hover:text-ink")}>
            {p.label}
          </button>
        ))}
      </div>
      <input type="date" className="input text-xs" value={filters.start || ""} min={meta.first_date} max={meta.last_date}
        onChange={(e) => setFilters({ ...filters, start: e.target.value })} aria-label="Start date" />
      <span className="text-muted text-xs">→</span>
      <input type="date" className="input text-xs" value={filters.end || ""} min={meta.first_date} max={meta.last_date}
        onChange={(e) => setFilters({ ...filters, end: e.target.value })} aria-label="End date" />
      <select className="input text-xs" value={filters.channel || ""} onChange={(e) => setFilters({ ...filters, channel: e.target.value || undefined })} aria-label="Channel">
        <option value="">All channels</option>
        {meta.channels.map((c) => <option key={c}>{c}</option>)}
      </select>
      <select className="input text-xs" value={filters.category || ""} onChange={(e) => setFilters({ ...filters, category: e.target.value || undefined })} aria-label="Category">
        <option value="">All categories</option>
        {meta.categories.map((c) => <option key={c}>{c}</option>)}
      </select>
    </div>
  );
}

export function addDays(d: string, n: number) {
  const x = new Date(d + "T00:00:00Z");
  x.setUTCDate(x.getUTCDate() + n);
  return x.toISOString().slice(0, 10);
}

export default function App() {
  const [meta, setMeta] = useState<Meta | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [filters, setFilters] = useState<Filters>({});
  const [assist, setAssist] = useState<{ open: boolean; q?: string }>({ open: false });
  const [theme, setTheme] = useState<string>(() => {
    try { return localStorage.getItem("theme") || ""; } catch { return ""; }
  });
  const loc = useLocation();

  useEffect(() => {
    let tries = 0;
    const load = () => get<Meta>("/meta").then((m) => {
      setMeta(m);
      setFilters({ start: addDays(m.train_end, 1), end: m.last_date });
    }).catch((e) => (tries++ < 40 ? setTimeout(load, 1500) : setErr(String(e))));
    load();
  }, []);
  useEffect(() => {
    if (theme) document.documentElement.setAttribute("data-theme", theme);
    else document.documentElement.removeAttribute("data-theme");
    try { localStorage.setItem("theme", theme); } catch { /* ignore */ }
  }, [theme]);

  const ctx = useMemo(() => ({ meta, filters, setFilters, openAssistant: (q?: string) => setAssist({ open: true, q }) }), [meta, filters]);
  const isPrint = loc.pathname.startsWith("/brief");

  if (!meta) return <div className="grid h-full place-items-center">{err ? <div className="text-crit text-sm">{err}</div> : <Loading label="Starting the analytics engine" />}</div>;

  return (
    <AppCtx.Provider value={ctx}>
      {isPrint ? (
        <Routes><Route path="/brief/:id" element={<Brief />} /></Routes>
      ) : (
        <div className="flex h-full">
          <aside className="no-print hidden w-56 shrink-0 flex-col border-r border-line bg-surface lg:flex">
            <div className="flex items-center gap-2 px-4 py-4">
              <div className="grid h-8 w-8 place-items-center rounded-lg bg-accent text-white"><Activity size={18} /></div>
              <div>
                <div className="text-sm font-semibold leading-tight">SATIM Pulse</div>
                <div className="text-[11px] text-muted leading-tight">Payment anomaly intelligence</div>
              </div>
            </div>
            <nav className="flex-1 space-y-0.5 px-2">
              {NAV.map((n) => (
                <NavLink key={n.to} to={n.to} end={n.end}
                  className={({ isActive }) => clsx("flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm",
                    isActive ? "bg-accent/10 font-medium text-accent" : "text-muted hover:bg-raised hover:text-ink")}>
                  <n.icon size={16} /> {n.label}
                </NavLink>
              ))}
            </nav>
            <div className="m-3 rounded-lg bg-raised p-3 text-[11px] text-muted">
              <div className="flex items-center gap-1.5 font-medium text-ink"><CalendarClock size={13} /> Data through {meta.last_date}</div>
              <div className="mt-1">Train ≤ {meta.train_end}. Operational anomalies only · card numbers never displayed.</div>
            </div>
          </aside>
          <main className="flex min-w-0 flex-1 flex-col">
            <header className="no-print sticky top-0 z-20 flex flex-wrap items-center justify-between gap-2 border-b border-line bg-page/90 px-4 py-2.5 backdrop-blur lg:px-6">
              <FilterBar meta={meta} filters={filters} setFilters={setFilters} />
              <div className="flex items-center gap-2">
                <button className="btn" onClick={() => setTheme(theme === "dark" ? "light" : "dark")} aria-label="Toggle theme">
                  {theme === "dark" ? <Sun size={15} /> : <Moon size={15} />}
                </button>
                <button className="btn-primary" onClick={() => setAssist({ open: true })}><MessageSquareText size={15} /> Ask the dashboard</button>
              </div>
            </header>
            <div className="lg:hidden no-print flex gap-1 overflow-x-auto border-b border-line px-3 py-2">
              {NAV.map((n) => (
                <NavLink key={n.to} to={n.to} end={n.end} className={({ isActive }) => clsx("whitespace-nowrap rounded-md px-2.5 py-1 text-xs", isActive ? "bg-accent text-white" : "text-muted")}>{n.label}</NavLink>
              ))}
            </div>
            <div className="flex-1 overflow-y-auto px-4 py-5 lg:px-6">
              <Routes>
                <Route path="/" element={<Overview />} />
                <Route path="/triage" element={<Triage />} />
                <Route path="/anomalies" element={<Anomalies />} />
                <Route path="/anomaly/:m/:d" element={<AnomalyDetail />} />
                <Route path="/merchants" element={<Merchants />} />
                <Route path="/merchants/:id" element={<MerchantDetail />} />
                <Route path="/transactions" element={<Transactions />} />
                <Route path="/network" element={<NetworkPage />} />
                <Route path="/forecast" element={<Forecast />} />
                <Route path="/model" element={<ModelLab />} />
              </Routes>
            </div>
          </main>
          {assist.open && (
            <div className="no-print fixed inset-y-0 right-0 z-40 flex w-full max-w-md flex-col border-l border-line bg-surface shadow-2xl">
              <div className="flex items-center justify-between border-b border-line px-4 py-3">
                <div>
                  <div className="text-sm font-semibold">Ask the dashboard</div>
                  <div className="text-[11px] text-muted">English · Français · Darija — answers only from computed metrics, runs on-premise</div>
                </div>
                <button className="btn" onClick={() => setAssist({ open: false })} aria-label="Close"><X size={15} /></button>
              </div>
              <AssistantPanel initial={assist.q} />
            </div>
          )}
        </div>
      )}
    </AppCtx.Provider>
  );
}
