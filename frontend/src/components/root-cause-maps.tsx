// Root-cause maps of the Network incidents screen: where (channel, category) and when
// (day, hour) problems happen. Values come from /ops/root-cause (AI engine results).

import { format, parseISO } from "date-fns"
import { ClockIcon, LayersIcon, LightbulbIcon, WaypointsIcon } from "lucide-react"

import { Heatmap, HeatLegend, TipRow, type HeatScale } from "@/components/heatmap"
import { GlowCard } from "@/components/motion"
import { Button } from "@/components/ui/button"
import { CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { fmtInt, fmtPercent } from "@/lib/format"
import type { RootCauseData } from "@/lib/ops-types"

const REJECT_DAY: HeatScale = { kind: "sequential", max: 0.5 }
const REJECT_HOUR: HeatScale = { kind: "sequential", max: 1 }
const RATIO: HeatScale = { kind: "diverging", span: 2 }

function dayColumns(days: string[]) {
  const every = days.length > 45 ? 7 : days.length > 21 ? 3 : 1
  return {
    every,
    columns: days.map((d) => ({ key: d, label: format(parseISO(d), every > 1 ? "d MMM" : "d"), title: format(parseISO(d), "EEE d MMM") })),
  }
}

function HowToRead({ children }: { children: React.ReactNode }) {
  return (
    <p className="flex gap-2 rounded-lg bg-tile p-3 text-xs leading-relaxed text-muted-foreground">
      <LightbulbIcon className="mt-0.5 size-3.5 shrink-0 text-foreground" />
      <span>{children}</span>
    </p>
  )
}

export function RootCauseMaps({ data, onFocusDay, index = 0 }: { data: RootCauseData; onFocusDay: (day: string | null) => void; index?: number }) {
  const { columns, every } = dayColumns(data.days)
  const focusLabel = format(parseISO(data.focus_day), "EEEE d MMMM")
  const highlight = { ...data.holidays, [data.focus_day]: `Selected: ${focusLabel}` }
  return (
    <>
      <GlowCard index={index}>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <WaypointsIcon className="size-4 text-muted-foreground" />
            Rejection rate · payment channel × day
          </CardTitle>
          <CardDescription>Share of payments rejected on each channel, day by day. Click a square to see that day hour by hour below.</CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col gap-3">
          <HeatLegend scale={REJECT_DAY} label="Rejected" stops={[{ value: 0, label: "0%" }, { value: 0.25, label: "25%" }, { value: 0.5, label: "50%+" }]} />
          <div className="overflow-x-auto">
            <div className="min-w-[640px]">
              <Heatmap
                label="Rejection rate by channel and day"
                scale={REJECT_DAY}
                rowLabelWidth={190}
                cellHeight={22}
                columnLabelEvery={every}
                highlightColumns={highlight}
                rows={data.channel_day.map((r) => ({ key: r.channel, label: r.channel }))}
                columns={columns}
                cells={data.channel_day.map((r) =>
                  r.days.map((c, i) => ({
                    value: c?.rate ?? null,
                    outline: data.days[i] === data.focus_day && Boolean(c),
                    onClick: () => onFocusDay(data.days[i]),
                    tooltip: c ? (
                      <div className="flex flex-col gap-1">
                        <span className="font-semibold">
                          {r.channel} · {format(parseISO(data.days[i]), "EEE d MMM")}
                        </span>
                        <TipRow label="Rejected" value={fmtPercent(c.rate)} />
                        <TipRow label="Payments" value={`${fmtInt(c.rejected)} of ${fmtInt(c.payments)}`} />
                        {data.holidays[data.days[i]] && <span className="text-[var(--status-warning)]">{data.holidays[data.days[i]]}</span>}
                      </div>
                    ) : undefined,
                  }))
                )}
              />
            </div>
          </div>
          <HowToRead>
            A single dark square means <strong className="text-foreground">one channel had a bad day across the whole network</strong> — usually a gateway or bank-side issue, not the
            merchants. Small channels (few payments) can look dark from just a couple of rejections: hover to see the counts.
          </HowToRead>
        </CardContent>
      </GlowCard>

      <GlowCard index={index + 1}>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <ClockIcon className="size-4 text-muted-foreground" />
            Rejection rate · channel × hour on {focusLabel}
          </CardTitle>
          <CardDescription>
            {data.focus_day === data.worst_day ? "The day with the worst network-wide rejection rate in the period." : "The day you selected in the map above."} Each square is one hour.
          </CardDescription>
          {data.focus_day !== data.worst_day && (
            <CardAction>
              <Button variant="outline" size="sm" onClick={() => onFocusDay(null)}>
                Back to the worst day
              </Button>
            </CardAction>
          )}
        </CardHeader>
        <CardContent className="flex flex-col gap-3">
          <HeatLegend scale={REJECT_HOUR} label="Rejected" stops={[{ value: 0, label: "0%" }, { value: 0.5, label: "50%" }, { value: 1, label: "100%" }]} />
          <div className="overflow-x-auto">
            <div className="min-w-[640px]">
              <Heatmap
                label={`Rejection rate by channel and hour on ${data.focus_day}`}
                scale={REJECT_HOUR}
                rowLabelWidth={190}
                cellHeight={22}
                columnLabelEvery={3}
                rows={data.channel_hour.map((r) => ({ key: r.channel, label: r.channel }))}
                columns={Array.from({ length: 24 }, (_, h) => ({ key: String(h), label: `${h}h`, title: `${String(h).padStart(2, "0")}:00–${String(h).padStart(2, "0")}:59` }))}
                cells={data.channel_hour.map((r) =>
                  r.hours.map((c, h) => ({
                    value: c?.rate ?? null,
                    tooltip: c ? (
                      <div className="flex flex-col gap-1">
                        <span className="font-semibold">
                          {r.channel} · {String(h).padStart(2, "0")}:00–{String(h).padStart(2, "0")}:59
                        </span>
                        <TipRow label="Rejected" value={fmtPercent(c.rate)} />
                        <TipRow label="Payments" value={`${fmtInt(c.rejected)} of ${fmtInt(c.payments)}`} />
                      </div>
                    ) : undefined,
                  }))
                )}
              />
            </div>
          </div>
          <HowToRead>
            A dark band on one row tells you <strong className="text-foreground">which channel</strong> failed and <strong className="text-foreground">between which hours</strong>. When many
            unrelated merchants fail on the same channel at the same hours, the cause is shared (gateway or authorisation side). Isolated squares are usually a handful of payments.
          </HowToRead>
        </CardContent>
      </GlowCard>

      <GlowCard index={index + 2}>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <LayersIcon className="size-4 text-muted-foreground" />
            Activity vs usual · merchant category × day
          </CardTitle>
          <CardDescription>Each day's transactions compared with that category's usual level for the same weekday.</CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col gap-3">
          <HeatLegend
            scale={RATIO}
            label="Compared with usual"
            stops={[
              { value: 0.25, label: "×¼" },
              { value: 0.5, label: "×½" },
              { value: 1, label: "usual" },
              { value: 2, label: "×2" },
              { value: 4, label: "×4" },
            ]}
          />
          <div className="overflow-x-auto">
            <div className="min-w-[640px]">
              <Heatmap
                label="Activity compared with usual by category and day"
                scale={RATIO}
                rowLabelWidth={190}
                cellHeight={22}
                columnLabelEvery={every}
                highlightColumns={data.holidays}
                rows={data.category_day.map((r) => ({ key: r.category, label: r.category }))}
                columns={columns}
                cells={data.category_day.map((r) =>
                  r.days.map((c, i) => ({
                    value: c?.ratio ?? null,
                    tooltip: c ? (
                      <div className="flex flex-col gap-1">
                        <span className="font-semibold">
                          {r.category} · {format(parseISO(data.days[i]), "EEE d MMM")}
                        </span>
                        <TipRow label="Transactions" value={fmtInt(c.actual)} />
                        <TipRow label="Usual for this weekday" value={fmtInt(c.usual)} />
                        <TipRow label="Compared with usual" value={c.ratio === null ? "—" : `${c.ratio >= 1 ? "+" : ""}${Math.round((c.ratio - 1) * 100)}%`} />
                        {data.holidays[data.days[i]] && <span className="text-[var(--status-warning)]">{data.holidays[data.days[i]]}</span>}
                      </div>
                    ) : undefined,
                  }))
                )}
              />
            </div>
          </div>
          <HowToRead>
            <strong className="text-foreground">Red = below usual, teal = above usual</strong>, near-blank = normal. A halving and a doubling look equally strong. A column that is red for some
            categories only (for example on a public holiday, shown in orange) is a calendar effect, not an incident.
          </HowToRead>
        </CardContent>
      </GlowCard>
    </>
  )
}
