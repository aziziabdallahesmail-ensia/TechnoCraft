import { AlertOctagonIcon, AlertTriangleIcon, CircleCheckIcon, CircleIcon, InfoIcon, XCircleIcon } from "lucide-react"

import { Badge } from "@/components/ui/badge"
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip"
import { ANOMALY_TYPE_HINT, ANOMALY_TYPE_LABEL, qualityFlagLabel } from "@/lib/format"
import type { AnomalyType, Criticality } from "@/lib/types"

const CRITICALITY: Record<Criticality, { color: string; icon: typeof InfoIcon; label: string }> = {
  critical: { color: "var(--status-critical)", icon: AlertOctagonIcon, label: "Critical" },
  high: { color: "var(--status-serious)", icon: AlertTriangleIcon, label: "High" },
  medium: { color: "var(--status-warning)", icon: InfoIcon, label: "Medium" },
  low: { color: "var(--muted-foreground)", icon: CircleIcon, label: "Low" },
}

/** Criticality always carries icon + label, never color alone. */
export function CriticalityBadge({ value }: { value: Criticality }) {
  const spec = CRITICALITY[value]
  const Icon = spec.icon
  return (
    <Badge variant="outline" className="gap-1" style={{ borderColor: spec.color }}>
      <Icon style={{ color: spec.color }} aria-hidden />
      {spec.label}
    </Badge>
  )
}

export function AnomalyTypeBadge({ value }: { value: AnomalyType }) {
  return (
    <Tooltip>
      <TooltipTrigger render={<Badge variant="secondary" className="cursor-help" />}>{ANOMALY_TYPE_LABEL[value] ?? value}</TooltipTrigger>
      <TooltipContent className="max-w-64">{ANOMALY_TYPE_HINT[value]}</TooltipContent>
    </Tooltip>
  )
}

/** Continuous anomaly score as a small meter (0..1 expected, clamped). */
export function ScoreMeter({ score }: { score: number }) {
  const pct = Math.max(0, Math.min(1, score)) * 100
  return (
    <div className="flex items-center gap-2" aria-label={`Anomaly score ${score.toFixed(3)}`}>
      <div className="h-1.5 w-16 overflow-hidden rounded-full bg-muted">
        <div className="h-full rounded-full bg-primary" style={{ width: `${pct}%` }} />
      </div>
      <span className="font-mono text-xs tabular-nums">{score.toFixed(3)}</span>
    </div>
  )
}

export function StatusBadge({ status }: { status: string }) {
  const s = status.toLowerCase()
  if (s === "accepted")
    return (
      <Badge variant="outline" className="gap-1">
        <CircleCheckIcon style={{ color: "var(--status-good)" }} aria-hidden />
        {status}
      </Badge>
    )
  if (s === "declined")
    return (
      <Badge variant="outline" className="gap-1">
        <XCircleIcon style={{ color: "var(--status-critical)" }} aria-hidden />
        {status}
      </Badge>
    )
  return <Badge variant="outline">{status}</Badge>
}

export function QualityFlags({ flags, compact = false }: { flags: string[]; compact?: boolean }) {
  if (!flags.length) return compact ? <span className="text-muted-foreground">—</span> : <span className="text-sm text-muted-foreground">No quality issues</span>
  if (compact)
    return (
      <Tooltip>
        <TooltipTrigger render={<Badge variant="outline" className="cursor-help gap-1" />}>
          <AlertTriangleIcon style={{ color: "var(--status-warning)" }} aria-hidden />
          {flags.length} flag{flags.length > 1 ? "s" : ""}
        </TooltipTrigger>
        <TooltipContent>
          <ul>
            {flags.map((flag) => (
              <li key={flag}>{qualityFlagLabel(flag)}</li>
            ))}
          </ul>
        </TooltipContent>
      </Tooltip>
    )
  return (
    <ul className="flex flex-col gap-1">
      {flags.map((flag) => (
        <li key={flag} className="flex items-start gap-2 text-sm">
          <AlertTriangleIcon className="mt-0.5 size-4 shrink-0" style={{ color: "var(--status-warning)" }} aria-hidden />
          <span>
            {qualityFlagLabel(flag)} <code className="text-xs text-muted-foreground">{flag}</code>
          </span>
        </li>
      ))}
    </ul>
  )
}
