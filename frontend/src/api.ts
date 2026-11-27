import { createContext, useContext, useEffect, useState } from "react";

export type Filters = { start?: string; end?: string; channel?: string; category?: string; asOf?: string };

export function qs(params: Record<string, any>) {
  const p = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== "") p.set(k, String(v));
  });
  const s = p.toString();
  return s ? `?${s}` : "";
}

// TechnoCraft backend: nginx (Docker) and Vite (dev) proxy /api/* to the FastAPI service
// and attach the backend API token themselves, so the browser never handles it.
export const API_BASE = `${(import.meta as any).env?.VITE_API_BASE ?? "/api"}/console`;

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const r = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: { Accept: "application/json", ...(init.headers || {}) },
  });
  if (r.status === 401) {
    throw new Error("401 The backend rejected the API token configured on the proxy (API_TOKEN in .env).");
  }
  if (!r.ok) {
    let detail = await r.text();
    try {
      const j = JSON.parse(detail);
      detail = typeof j.detail === "string" ? j.detail : j.detail?.message ?? detail;
    } catch { /* keep text */ }
    throw new Error(`${r.status} ${detail}`);
  }
  return r.json();
}

export async function get<T = any>(path: string, params: Record<string, any> = {}): Promise<T> {
  return request<T>(`${path}${qs(params)}`);
}

export async function post<T = any>(path: string, body: any): Promise<T> {
  return request<T>(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
}

/** Small data hook: refetches whenever `deps` change. */
export function useApi<T = any>(path: string | null, params: Record<string, any> = {}, deps: any[] = []) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const key = path + qs(params);
  useEffect(() => {
    if (!path) return;
    let alive = true;
    setLoading(true);
    get<T>(path, params)
      .then((d) => alive && (setData(d), setError(null)))
      .catch((e) => alive && setError(String(e)))
      .finally(() => alive && setLoading(false));
    return () => {
      alive = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, ...deps]);
  return { data, error, loading, setData };
}

export type Meta = {
  dates: string[]; first_date: string; last_date: string; train_end: string;
  merchants: { id: string; category: string }[]; channels: string[]; categories: string[]; statuses: string[];
  holidays: Record<string, string>; signals: Record<string, { label: string; family: string; owner: string }>;
  thresholds: { open: number; extend: number; open_evidence: number }; submission: any;
};

export const AppCtx = createContext<{ meta: Meta | null; filters: Filters; setFilters: (f: Filters) => void; openAssistant: (q?: string) => void }>({
  meta: null, filters: {}, setFilters: () => {}, openAssistant: () => {},
});
export const useApp = () => useContext(AppCtx);

export const fmt = {
  int: (v?: number | null) => (v === null || v === undefined ? "—" : Math.round(v).toLocaleString("fr-DZ").replace(/ /g, " ")),
  dzd: (v?: number | null) => {
    if (v === null || v === undefined) return "—";
    const a = Math.abs(v);
    if (a >= 1e9) return `${(v / 1e9).toFixed(2)} B DZD`;
    if (a >= 1e6) return `${(v / 1e6).toFixed(2)} M DZD`;
    if (a >= 1e3) return `${(v / 1e3).toFixed(1)} k DZD`;
    return `${Math.round(v)} DZD`;
  },
  pct: (v?: number | null, d = 1) => (v === null || v === undefined ? "—" : `${(v * 100).toFixed(d)}%`),
  delta: (v?: number | null) => (v === null || v === undefined ? "" : `${v >= 0 ? "+" : ""}${(v * 100).toFixed(1)}%`),
  day: (d: string) => new Date(d + "T00:00:00").toLocaleDateString("en-GB", { day: "2-digit", month: "short" }),
  dayLong: (d: string) => new Date(d + "T00:00:00").toLocaleDateString("en-GB", { weekday: "short", day: "2-digit", month: "short", year: "numeric" }),
};

export function indicatorValue(kind: string | undefined, v: number | null | undefined) {
  if (v === null || v === undefined) return "—";
  if (kind && kind.endsWith("rate")) return fmt.pct(v, 0);
  if (kind === "value") return fmt.dzd(v);
  return v >= 10 ? Math.round(v).toString() : v.toFixed(1);
}
