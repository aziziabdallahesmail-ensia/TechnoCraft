import { ShapesIcon } from "lucide-react"

import { Badge } from "@/components/ui/badge"
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { ANOMALY_TYPE_HINT, ANOMALY_TYPE_LABEL, fmtPercent } from "@/lib/format"
import type { Anomaly, AnomalyType } from "@/lib/types"

function certainty(confidence: number) {
  if (confidence >= 0.8) return { label: "Clear", variant: "secondary" as const }
  if (confidence >= 0.6) return { label: "Likely", variant: "outline" as const }
  return { label: "Uncertain", variant: "outline" as const }
}

/** Predicted anomaly type of an incident: how much of the detector evidence points to each type. */
export function TypePrediction({ anomaly }: { anomaly: Anomaly }) {
  const scores = anomaly.type_scores
  if (!scores || anomaly.type_confidence == null) return null
  const ranked = (Object.entries(scores) as [AnomalyType, number][]).sort((a, b) => b[1] - a[1])
  const level = certainty(anomaly.type_confidence)
  const days = anomaly.days ?? 1
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <ShapesIcon className="size-4 text-muted-foreground" />
          Predicted type: {ANOMALY_TYPE_LABEL[anomaly.anomaly_type]}
        </CardTitle>
        <CardDescription>
          Share of the detectors' evidence pointing to each type, over {days === 1 ? "the flagged day" : `all ${days} flagged days`}. {ANOMALY_TYPE_HINT[anomaly.anomaly_type]}
        </CardDescription>
        <CardAction>
          <Badge variant={level.variant}>
            {level.label} · {fmtPercent(anomaly.type_confidence, 0)}
          </Badge>
        </CardAction>
      </CardHeader>
      <CardContent className="flex flex-col gap-2.5">
        {ranked.map(([type, share], i) => (
          <div key={type} className="grid grid-cols-[minmax(0,11rem)_1fr_3rem] items-center gap-3 text-sm">
            <span className={i === 0 ? "font-semibold" : "text-muted-foreground"} title={ANOMALY_TYPE_HINT[type]}>
              {ANOMALY_TYPE_LABEL[type]}
            </span>
            <div className="h-2.5 overflow-hidden rounded-full bg-foreground/8">
              <div
                className="animate-grow-x h-full rounded-full"
                style={{ width: `${Math.max(share * 100, share > 0 ? 1.5 : 0)}%`, background: i === 0 ? "var(--chart-1)" : "var(--muted-foreground)", opacity: i === 0 ? 1 : 0.45, ["--i" as string]: i }}
              />
            </div>
            <span className="text-right font-mono text-xs tabular-nums">{fmtPercent(share, 0)}</span>
          </div>
        ))}
        {anomaly.type_runner_up && (
          <p className="text-sm text-muted-foreground">
            Mixed incident: it also shows strong signs of <strong className="text-foreground">{ANOMALY_TYPE_LABEL[anomaly.type_runner_up].toLowerCase()}</strong>. The owner team of both types may need to look.
          </p>
        )}
      </CardContent>
    </Card>
  )
}
