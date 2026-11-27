import clsx from "clsx";
import {
  Activity, AlertOctagon, Info, AlertTriangle, ArrowDownRight, ArrowUpRight, Ban, CircleCheck, CircleDot, Coins, PauseCircle,
  Repeat, Shuffle, TrendingDown, TrendingUp, Undo2, XCircle,
} from "lucide-react";
import type { ReactNode } from "react";

/** Long explanations live behind an ⓘ so the page stays calm; short ones are shown inline. */
const isLong = (n: ReactNode) => typeof n === "string" && n.length > 70;

export function InfoTip({ children }: { children: ReactNode }) {
  return (
    <span className="group relative inline-flex align-middle">
      <Info size={14} className="text-muted/70 hover:text-ink cursor-help" aria-hidden />
      <span role="tooltip" className="pointer-events-none absolute left-1/2 top-full z-30 mt-2 w-72 -translate-x-1/2 rounded-lg border border-line bg-surface px-3 py-2 text-xs font-normal leading-relaxed text-muted opacity-0 shadow-lg transition-opacity group-hover:opacity-100">
        {children}
      </span>
    </span>
  );
}

export function Card({ title, subtitle, right, children, className, pad = true }: {
  title?: ReactNode; subtitle?: ReactNode; right?: ReactNode; children: ReactNode; className?: string; pad?: boolean;
}) {
  return (
    <section className={clsx("card", className)}>
      {(title || right) && (
        <header className="flex items-start justify-between gap-4 px-5 pt-5 pb-3">
          <div className="min-w-0">
            {title && <h3 className="flex items-center gap-1.5 text-sm font-semibold">{title}{subtitle && isLong(subtitle) && <InfoTip>{subtitle}</InfoTip>}</h3>}
            {subtitle && !isLong(subtitle) && <p className="text-xs text-muted mt-1">{subtitle}</p>}
          </div>
          {right}
        </header>
      )}
      <div className={clsx(pad && "px-5 pb-5", !title && pad && "pt-5")}>{children}</div>
    </section>
  );
}

export function Stat({ label, value, delta, deltaGood = "up", hint, icon }: {
  label: string; value: ReactNode; delta?: number | null; deltaGood?: "up" | "down"; hint?: ReactNode; icon?: ReactNode;
}) {
  const hasDelta = delta !== undefined && delta !== null && isFinite(delta);
  const good = hasDelta && ((delta! >= 0 && deltaGood === "up") || (delta! < 0 && deltaGood === "down"));
  return (
    <div className="card px-5 py-4">
      <div className="flex items-center justify-between text-xs font-medium text-muted">
        <span>{label}</span>
        {icon}
      </div>
      <div className="mt-2 text-2xl font-semibold tracking-tight tnum">{value}</div>
      <div className="mt-1.5 flex min-w-0 items-center gap-2 text-xs" title={typeof hint === "string" ? hint : undefined}>
        {hasDelta && (
          <span className={clsx("inline-flex items-center gap-0.5 font-medium", good ? "text-good" : "text-crit")}>
            {delta! >= 0 ? <ArrowUpRight size={13} /> : <ArrowDownRight size={13} />}
            {(Math.abs(delta!) * 100).toFixed(1)}%
          </span>
        )}
        {hint && <span className="truncate text-muted">{hint}</span>}
      </div>
    </div>
  );
}

const CRIT: Record<string, { cls: string; icon: any }> = {
  Critical: { cls: "bg-crit/10 text-crit ring-crit/30", icon: AlertOctagon },
  High: { cls: "bg-serious/10 text-serious ring-serious/30", icon: AlertTriangle },
  Medium: { cls: "bg-warn/10 text-warn ring-warn/30", icon: CircleDot },
  Low: { cls: "bg-raised text-muted ring-line", icon: CircleDot },
};

export function CritBadge({ level }: { level?: string | null }) {
  if (!level) return null;
  const c = CRIT[level] || CRIT.Low;
  const I = c.icon;
  return (
    <span className={clsx("inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset", c.cls)}>
      <I size={12} /> {level}
    </span>
  );
}

const STATUS: Record<string, { cls: string; icon: any }> = {
  Ongoing: { cls: "bg-crit/10 text-crit ring-crit/30", icon: Activity },
  Recovering: { cls: "bg-warn/10 text-warn ring-warn/30", icon: Repeat },
  Resolved: { cls: "bg-good/10 text-good ring-good/30", icon: CircleCheck },
  Anomaly: { cls: "bg-crit/10 text-crit ring-crit/30", icon: AlertTriangle },
  Watch: { cls: "bg-warn/10 text-warn ring-warn/30", icon: CircleDot },
  Normal: { cls: "bg-good/10 text-good ring-good/30", icon: CircleCheck },
};

export function StatusBadge({ status }: { status: string }) {
  const c = STATUS[status] || STATUS.Normal;
  const I = c.icon;
  return (
    <span className={clsx("inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset", c.cls)}>
      <I size={12} /> {status}
    </span>
  );
}

export const SIGNAL_ICON: Record<string, any> = {
  DROP_VOLUME: TrendingDown, INTERRUPTION: PauseCircle, SURGE_VOLUME: TrendingUp, SPIKE_AMOUNT: Coins,
  SPIKE_DECLINED: Ban, SPIKE_CANCELLED: XCircle, SPIKE_REFUNDED: Undo2, CHANNEL_SHIFT: Shuffle, DRIFT_DOWN: TrendingDown,
  ATYPICAL: Activity,
};

export function SignalTag({ signal, label }: { signal?: string | null; label?: string }) {
  if (!signal) return null;
  const I = SIGNAL_ICON[signal] || Activity;
  return (
    <span className="inline-flex items-center gap-1.5 text-sm">
      <I size={14} className="text-muted shrink-0" />
      <span>{label || signal.replace(/_/g, " ").toLowerCase()}</span>
    </span>
  );
}

export function ScorePill({ score }: { score?: number | null }) {
  if (score === null || score === undefined) return <span>—</span>;
  const cls = score >= 90 ? "bg-crit" : score >= 78 ? "bg-serious" : score >= 60 ? "bg-warn" : "bg-muted/40";
  return (
    <span className="inline-flex items-center gap-2 tnum">
      <span className="h-1.5 w-12 rounded-full bg-raised overflow-hidden">
        <span className={clsx("block h-full rounded-full", cls)} style={{ width: `${Math.min(100, score)}%` }} />
      </span>
      <span className="text-sm font-medium w-7 text-right">{Math.round(score)}</span>
    </span>
  );
}

export function HealthRing({ value, size = 44 }: { value?: number | null; size?: number }) {
  const v = value ?? 0;
  const r = size / 2 - 4;
  const c = 2 * Math.PI * r;
  const col = v >= 80 ? "var(--c-good)" : v >= 50 ? "var(--c-warning)" : "var(--c-critical)";
  return (
    <svg width={size} height={size} className="shrink-0" role="img" aria-label={`Health ${Math.round(v)} of 100`}>
      <circle cx={size / 2} cy={size / 2} r={r} stroke="var(--c-grid)" strokeWidth={4} fill="none" />
      <circle cx={size / 2} cy={size / 2} r={r} stroke={col} strokeWidth={4} fill="none" strokeLinecap="round"
        strokeDasharray={`${(c * v) / 100} ${c}`} transform={`rotate(-90 ${size / 2} ${size / 2})`} />
      <text x="50%" y="50%" dominantBaseline="central" textAnchor="middle" className="fill-current text-[11px] font-semibold">
        {Math.round(v)}
      </text>
    </svg>
  );
}

export function Loading({ label = "Loading" }: { label?: string }) {
  return (
    <div className="flex items-center gap-2 p-6 text-sm text-muted">
      <span className="h-3 w-3 animate-spin rounded-full border-2 border-accent border-t-transparent" /> {label}…
    </div>
  );
}

export function ErrorBox({ error }: { error: string }) {
  return <div className="card p-4 text-sm text-crit">Could not load data: {error}</div>;
}

export function PageHeader({ title, subtitle, right }: { title: ReactNode; subtitle?: ReactNode; right?: ReactNode }) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div>
        <h1 className="flex items-center gap-2 text-xl font-semibold tracking-tight">{title}{subtitle && isLong(subtitle) && <InfoTip>{subtitle}</InfoTip>}</h1>
        {subtitle && !isLong(subtitle) && <p className="text-sm text-muted mt-1">{subtitle}</p>}
      </div>
      {right}
    </div>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="p-6 text-center text-sm text-muted">{children}</div>;
}
