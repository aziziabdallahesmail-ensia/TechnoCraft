// Motion primitives. All animations are short, eased, and disabled when the
// operator's system asks for reduced motion.

import * as React from "react"

import { Card } from "@/components/ui/card"
import { cn } from "cn"

export function prefersReducedMotion() {
  return typeof window !== "undefined" && window.matchMedia("(prefers-reduced-motion: reduce)").matches
}

/** Animates a number from its previous value to `value` (ease-out cubic). */
export function useCountUp(value: number | null, duration = 900) {
  const [display, setDisplay] = React.useState<number | null>(value === null ? null : 0)
  const from = React.useRef(0)
  React.useEffect(() => {
    if (value === null) return
    if (prefersReducedMotion()) {
      from.current = value
      const id = requestAnimationFrame(() => setDisplay(value))
      return () => cancelAnimationFrame(id)
    }
    const start = performance.now()
    const origin = from.current
    let frame = 0
    const tick = (now: number) => {
      const t = Math.min(1, (now - start) / duration)
      const eased = 1 - Math.pow(1 - t, 3)
      setDisplay(origin + (value - origin) * eased)
      if (t < 1) frame = requestAnimationFrame(tick)
      else from.current = value
    }
    frame = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(frame)
  }, [value, duration])
  return value === null ? null : display
}

export function CountUp({ value, format }: { value: number | null; format: (v: number | null) => string }) {
  const display = useCountUp(value)
  return (
    <span className="tabular-nums" aria-label={format(value)}>
      {format(display)}
    </span>
  )
}

/** Card with a soft light that follows the pointer and a staggered entrance. */
export function GlowCard({ index = 0, className, style, onMouseMove, ...props }: React.ComponentProps<typeof Card> & { index?: number }) {
  return (
    <Card
      {...props}
      className={cn("card-glow animate-rise", className)}
      style={{ ...style, ["--i" as string]: index }}
      onMouseMove={(event) => {
        const rect = event.currentTarget.getBoundingClientRect()
        event.currentTarget.style.setProperty("--mx", `${event.clientX - rect.left}px`)
        event.currentTarget.style.setProperty("--my", `${event.clientY - rect.top}px`)
        onMouseMove?.(event)
      }}
    />
  )
}

/** Compact column chart that grows from the baseline (like a contribution history). */
export function MiniBars({
  values,
  labels,
  highlightLast = true,
  height = 150,
  format,
  className,
}: {
  values: number[]
  labels?: string[]
  highlightLast?: boolean
  height?: number
  format?: (v: number) => string
  className?: string
}) {
  const max = Math.max(...values, 1)
  return (
    <div className={cn("flex flex-col gap-2", className)}>
      <div className="flex items-end gap-[clamp(3px,0.5vw,8px)]" style={{ height }} role="img" aria-label="Daily activity bars">
        {values.map((value, index) => (
          <div key={index} className="group/bar relative flex h-full flex-1 items-end">
            <div
              className={cn(
                "animate-grow-y w-full rounded-md bg-chart-1 transition-opacity",
                highlightLast && index !== values.length - 1 && "opacity-80",
                "group-hover/bar:opacity-100"
              )}
              style={{ height: `${Math.max(2, (value / max) * 100)}%`, ["--i" as string]: index }}
            />
            {format && (
              <span className="pointer-events-none absolute -top-7 left-1/2 z-10 -translate-x-1/2 rounded-md bg-popover px-1.5 py-0.5 text-[0.7rem] font-semibold whitespace-nowrap opacity-0 shadow ring-1 ring-border transition-opacity group-hover/bar:opacity-100">
                {format(value)}
              </span>
            )}
          </div>
        ))}
      </div>
      {labels && (
        <div className="flex gap-[clamp(3px,0.5vw,8px)] text-[0.7rem] text-muted-foreground">
          {labels.map((label, index) => (
            <span key={index} className="flex-1 truncate text-center">
              {label}
            </span>
          ))}
        </div>
      )}
    </div>
  )
}

/** Thin progress meter that fills on mount. */
export function Meter({ value, color = "var(--primary)", index = 0, className }: { value: number; color?: string; index?: number; className?: string }) {
  const pct = Math.max(0, Math.min(1, value)) * 100
  return (
    <div className={cn("h-1.5 w-full overflow-hidden rounded-full bg-foreground/10", className)} role="meter" aria-valuenow={Math.round(pct)} aria-valuemin={0} aria-valuemax={100}>
      <div className="animate-grow-x h-full rounded-full" style={{ width: `${pct}%`, background: color, ["--i" as string]: index }} />
    </div>
  )
}

/** Small "UPCOMING"-style tile used inside cards. */
export function StatTile({ label, value, sub, className }: { label: string; value: React.ReactNode; sub?: React.ReactNode; className?: string }) {
  return (
    <div className={cn("flex min-w-0 flex-col gap-1 rounded-xl bg-tile p-3.5", className)}>
      <span className="text-[0.7rem] font-semibold tracking-[0.08em] text-muted-foreground uppercase">{label}</span>
      <span className="truncate text-lg font-bold tracking-tight">{value}</span>
      {sub && <span className="truncate text-sm text-muted-foreground">{sub}</span>}
    </div>
  )
}

/** Heartbeat line: a payment "pulse" travelling across the header while data is live. */
export function PulseLine({ color, active = true, className }: { color: string; active?: boolean; className?: string }) {
  const path = "M0 12 H26 L31 12 L35 3 L40 21 L45 7 L49 12 H70 L74 12 L77 8 L80 16 L83 12 H120"
  return (
    <svg viewBox="0 0 120 24" className={cn("h-5 w-20", className)} aria-hidden fill="none">
      <path d={path} stroke={color} strokeOpacity={0.25} strokeWidth={1.6} strokeLinejoin="round" strokeLinecap="round" />
      {active && (
        <path d={path} stroke={color} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" className="animate-trace" style={{ filter: `drop-shadow(0 0 3px ${color})` }} />
      )}
    </svg>
  )
}

/**
 * Animated payment network: merchant nodes linked to central switches, with
 * small transaction pulses travelling along the links (a few are red =
 * rejected). Canvas, ~60 nodes, paused when the tab is hidden.
 */
export function NetworkBackdrop({ className }: { className?: string }) {
  const ref = React.useRef<HTMLCanvasElement>(null)
  React.useEffect(() => {
    const canvas = ref.current
    if (!canvas) return
    const ctx = canvas.getContext("2d")
    if (!ctx) return
    const reduced = prefersReducedMotion()
    let width = 0
    let height = 0
    let frame = 0
    const dpr = Math.min(window.devicePixelRatio || 1, 2)
    type Node = { x: number; y: number; r: number; hub: boolean }
    type Pulse = { from: Node; to: Node; t: number; speed: number; rejected: boolean }
    let nodes: Node[] = []
    let links: [Node, Node][] = []
    const pulses: Pulse[] = []

    const build = () => {
      width = canvas.clientWidth
      height = canvas.clientHeight
      canvas.width = width * dpr
      canvas.height = height * dpr
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
      const hubs: Node[] = Array.from({ length: 4 }, (_, i) => ({
        x: width * (0.2 + 0.6 * ((i % 2) + 0.15 * Math.sin(i * 2.1))),
        y: height * (0.25 + 0.5 * Math.floor(i / 2) + 0.06 * Math.cos(i)),
        r: 4,
        hub: true,
      }))
      const merchants: Node[] = Array.from({ length: Math.round(Math.min(70, (width * height) / 22000)) }, () => ({
        x: Math.random() * width,
        y: Math.random() * height,
        r: 1.6 + Math.random() * 1.2,
        hub: false,
      }))
      nodes = [...hubs, ...merchants]
      links = merchants.map((m) => {
        const hub = hubs.reduce((best, h) => (Math.hypot(h.x - m.x, h.y - m.y) < Math.hypot(best.x - m.x, best.y - m.y) ? h : best))
        return [m, hub] as [Node, Node]
      })
      for (let i = 0; i < hubs.length; i++) links.push([hubs[i], hubs[(i + 1) % hubs.length]])
    }

    const draw = () => {
      ctx.clearRect(0, 0, width, height)
      ctx.lineWidth = 1
      for (const [a, b] of links) {
        ctx.strokeStyle = a.hub && b.hub ? "rgba(255,255,255,0.10)" : "rgba(255,255,255,0.05)"
        ctx.beginPath()
        ctx.moveTo(a.x, a.y)
        ctx.lineTo(b.x, b.y)
        ctx.stroke()
      }
      for (const n of nodes) {
        ctx.fillStyle = n.hub ? "rgba(126,211,33,0.9)" : "rgba(255,255,255,0.35)"
        ctx.beginPath()
        ctx.arc(n.x, n.y, n.r, 0, Math.PI * 2)
        ctx.fill()
        if (n.hub) {
          ctx.strokeStyle = "rgba(126,211,33,0.25)"
          ctx.beginPath()
          ctx.arc(n.x, n.y, 10, 0, Math.PI * 2)
          ctx.stroke()
        }
      }
      if (!reduced && Math.random() < 0.35 && pulses.length < 40) {
        const [a, b] = links[Math.floor(Math.random() * links.length)]
        const forward = Math.random() < 0.5
        pulses.push({ from: forward ? a : b, to: forward ? b : a, t: 0, speed: 0.006 + Math.random() * 0.01, rejected: Math.random() < 0.06 })
      }
      for (let i = pulses.length - 1; i >= 0; i--) {
        const p = pulses[i]
        p.t += p.speed
        if (p.t >= 1) {
          pulses.splice(i, 1)
          continue
        }
        const x = p.from.x + (p.to.x - p.from.x) * p.t
        const y = p.from.y + (p.to.y - p.from.y) * p.t
        const color = p.rejected ? "229,55,63" : "126,211,33"
        const glow = ctx.createRadialGradient(x, y, 0, x, y, 8)
        glow.addColorStop(0, `rgba(${color},0.9)`)
        glow.addColorStop(1, `rgba(${color},0)`)
        ctx.fillStyle = glow
        ctx.beginPath()
        ctx.arc(x, y, 8, 0, Math.PI * 2)
        ctx.fill()
      }
      if (!reduced && !document.hidden) frame = requestAnimationFrame(draw)
    }

    build()
    draw()
    const onResize = () => {
      build()
      if (reduced) draw()
    }
    const onVisible = () => {
      cancelAnimationFrame(frame)
      if (!document.hidden && !reduced) frame = requestAnimationFrame(draw)
    }
    window.addEventListener("resize", onResize)
    document.addEventListener("visibilitychange", onVisible)
    return () => {
      cancelAnimationFrame(frame)
      window.removeEventListener("resize", onResize)
      document.removeEventListener("visibilitychange", onVisible)
    }
  }, [])
  return <canvas ref={ref} className={cn("pointer-events-none absolute inset-0 h-full w-full", className)} aria-hidden />
}
