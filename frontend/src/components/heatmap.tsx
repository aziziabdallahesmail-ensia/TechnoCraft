// Heatmap ("map") used across the console: a grid where each cell is coloured by a value.
// Sequential maps use one hue (status red) from the card surface to full strength, so
// darker/stronger = more; diverging maps use red (below usual) and teal (above usual) around a
// neutral surface. Cells can be outlined (flagged), hovered (tooltip) and clicked (drill down).
// Plain HTML grid: crisp at any size, keyboard-focusable cells, works in both themes.

import * as React from "react"

import { cn } from "cn"

export type HeatScale =
  | { kind: "sequential"; max: number; color?: string }
  | { kind: "diverging"; /** log2 span shown at full strength, e.g. 2 = ×4 */ span: number; low?: string; high?: string }

export interface HeatCell {
  value: number | null
  outline?: boolean
  tooltip?: React.ReactNode
  onClick?: () => void
  ariaLabel?: string
}

export function cellColor(value: number | null, scale: HeatScale): string {
  if (value === null || Number.isNaN(value)) return "transparent"
  if (scale.kind === "sequential") {
    const t = Math.max(0, Math.min(1, value / scale.max))
    // convex ramp: weak values stay close to the surface so strong ones stand out
    const strength = Math.pow(t, 1.8)
    if (strength < 0.03) return "color-mix(in oklab, var(--foreground) 6%, transparent)"
    return `color-mix(in oklab, ${scale.color ?? "var(--status-critical)"} ${Math.round(6 + strength * 94)}%, color-mix(in oklab, var(--foreground) 6%, var(--card)))`
  }
  if (value <= 0) return `color-mix(in oklab, ${scale.low ?? "var(--status-critical)"} 100%, var(--card))`
  const l = Math.log2(value)
  const t = Math.max(-1, Math.min(1, l / scale.span))
  if (Math.abs(t) < 0.08) return "color-mix(in oklab, var(--foreground) 6%, transparent)"
  const hue = t < 0 ? (scale.low ?? "var(--status-critical)") : (scale.high ?? "var(--chart-3)")
  return `color-mix(in oklab, ${hue} ${Math.round(12 + Math.abs(t) * 88)}%, var(--card))`
}

export function Heatmap({
  rows,
  columns,
  cells,
  scale,
  rowLabelWidth = 96,
  cellHeight = 16,
  highlightColumns,
  columnLabelEvery = 1,
  onRowClick,
  className,
  label,
}: {
  rows: { key: string; label: React.ReactNode }[]
  columns: { key: string; label: string; title?: string }[]
  cells: HeatCell[][]
  scale: HeatScale
  rowLabelWidth?: number
  cellHeight?: number
  /** column keys drawn with an accent label (holidays, focus day) */
  highlightColumns?: Record<string, string>
  columnLabelEvery?: number
  onRowClick?: (key: string) => void
  className?: string
  label: string
}) {
  const [tip, setTip] = React.useState<{ x: number; y: number; content: React.ReactNode } | null>(null)
  const ref = React.useRef<HTMLDivElement>(null)
  const show = (event: React.MouseEvent | React.FocusEvent, content: React.ReactNode) => {
    const box = ref.current?.getBoundingClientRect()
    const target = (event.currentTarget as HTMLElement).getBoundingClientRect()
    if (!box) return
    setTip({ x: target.left - box.left + target.width / 2, y: target.top - box.top, content })
  }
  const template = `${rowLabelWidth}px repeat(${columns.length}, minmax(6px, 1fr))`
  return (
    <div ref={ref} className={cn("relative w-full", className)} role="grid" aria-label={label} onMouseLeave={() => setTip(null)}>
      <div className="grid gap-[2px]" style={{ gridTemplateColumns: template }}>
        {rows.map((row, r) => (
          <React.Fragment key={row.key}>
            <div
              role="rowheader"
              className={cn("flex items-center truncate pr-2 text-[11px] text-muted-foreground", onRowClick && "cursor-pointer hover:text-foreground")}
              style={{ height: cellHeight }}
              onClick={onRowClick ? () => onRowClick(row.key) : undefined}
            >
              {row.label}
            </div>
            {cells[r].map((cell, c) => (
              <div
                key={columns[c].key}
                role="gridcell"
                tabIndex={cell.tooltip ? 0 : -1}
                aria-label={cell.ariaLabel}
                className={cn(
                  "rounded-[3px] transition-[transform,box-shadow] duration-100 outline-none",
                  cell.value === null && "bg-transparent",
                  cell.outline && "ring-2 ring-foreground/85 ring-inset",
                  cell.onClick && "cursor-pointer",
                  cell.tooltip && "hover:z-10 hover:scale-[1.35] hover:shadow-md focus-visible:z-10 focus-visible:scale-[1.35] focus-visible:ring-2 focus-visible:ring-primary"
                )}
                style={{ height: cellHeight, background: cellColor(cell.value, scale) }}
                onMouseEnter={cell.tooltip ? (e) => show(e, cell.tooltip) : undefined}
                onFocus={cell.tooltip ? (e) => show(e, cell.tooltip) : undefined}
                onBlur={() => setTip(null)}
                onClick={cell.onClick}
                onKeyDown={cell.onClick ? (e) => (e.key === "Enter" || e.key === " ") && cell.onClick?.() : undefined}
              />
            ))}
          </React.Fragment>
        ))}
        <div />
        {columns.map((col, c) => {
          const accent = highlightColumns?.[col.key]
          const showLabel = c % columnLabelEvery === 0 || accent
          return (
            <div
              key={col.key}
              title={accent ?? col.title}
              className={cn("pt-1 text-center text-[10px] leading-tight tabular-nums", accent ? "font-bold text-[var(--status-warning)]" : "text-muted-foreground")}
            >
              {showLabel ? col.label : ""}
            </div>
          )
        })}
      </div>
      {tip && (
        <div
          className="pointer-events-none absolute z-20 w-max max-w-72 -translate-x-1/2 -translate-y-[calc(100%+8px)] rounded-lg bg-popover px-3 py-2 text-xs text-popover-foreground shadow-lg ring-1 ring-border"
          style={{ left: tip.x, top: tip.y }}
          role="tooltip"
        >
          {tip.content}
        </div>
      )}
    </div>
  )
}

/** Colour legend for a heatmap: gradient bar with labelled stops. */
export function HeatLegend({ scale, stops, label }: { scale: HeatScale; stops: { value: number; label: string }[]; label: string }) {
  const min = stops[0].value
  const max = stops[stops.length - 1].value
  const pos = (v: number) =>
    scale.kind === "diverging" ? ((Math.log2(v) - Math.log2(min)) / (Math.log2(max) - Math.log2(min))) * 100 : ((v - min) / (max - min)) * 100
  const gradient = Array.from({ length: 11 }, (_, i) => {
    const t = i / 10
    const v = scale.kind === "diverging" ? Math.pow(2, Math.log2(min) + t * (Math.log2(max) - Math.log2(min))) : min + t * (max - min)
    return `${cellColor(v, scale)} ${t * 100}%`
  }).join(", ")
  return (
    <div className="flex items-center gap-3 text-[11px] text-muted-foreground">
      <span>{label}</span>
      <div className="relative w-48">
        <div className="h-2.5 rounded-full ring-1 ring-border" style={{ background: `linear-gradient(to right, ${gradient})` }} />
        <div className="relative mt-1 h-3">
          {stops.map((s) => (
            <span key={s.label} className="absolute -translate-x-1/2 tabular-nums" style={{ left: `${pos(s.value)}%` }}>
              {s.label}
            </span>
          ))}
        </div>
      </div>
    </div>
  )
}

export function TipRow({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div className="flex justify-between gap-4">
      <span className="text-muted-foreground">{label}</span>
      <span className="font-mono font-medium tabular-nums">{value}</span>
    </div>
  )
}
