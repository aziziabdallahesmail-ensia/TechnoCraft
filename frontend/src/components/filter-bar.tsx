import { useQuery } from "@tanstack/react-query"
import { addDays, differenceInCalendarDays, format, parseISO } from "date-fns"
import { CalendarIcon, FilterXIcon, XIcon } from "lucide-react"
import * as React from "react"
import type { DateRange } from "react-day-picker"

import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Calendar } from "@/components/ui/calendar"
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover"
import { Select, SelectContent, SelectGroup, SelectItem, SelectLabel, SelectSeparator, SelectTrigger, SelectValue } from "@/components/ui/select"
import { useApi } from "@/lib/auth"
import { displayKey } from "@/lib/format"
import { countActive, SPLIT_LABEL, useFilters, type FilterKey } from "@/lib/filters"
import type { Context, SourceSplit } from "@/lib/types"
import { cn } from "cn"

const ALL = "__all__"

export function FilterSelect({
  label,
  allLabel,
  value,
  options,
  onChange,
  disabled,
  className,
  renderLabel = displayKey,
}: {
  label: string
  allLabel: string
  value: string | null | undefined
  options: string[]
  onChange: (value: string | null) => void
  disabled?: boolean
  className?: string
  renderLabel?: (value: string) => string
}) {
  // Keep a selected value visible even if the current option list no longer contains it.
  const values = value && !options.includes(value) ? [value, ...options] : options
  const items = [{ value: ALL, label: allLabel }, ...values.map((v) => ({ value: v, label: renderLabel(v) }))]
  return (
    <Select
      items={items}
      value={value ?? ALL}
      onValueChange={(next) => onChange(!next || next === ALL ? null : String(next))}
      disabled={disabled}
    >
      <SelectTrigger
        aria-label={label}
        className={cn("h-9 max-w-60 min-w-40 rounded-lg bg-card", value && "border-primary/60 bg-primary/5", className)}
      >
        <SelectValue />
      </SelectTrigger>
      <SelectContent alignItemWithTrigger={false} align="start">
        <SelectGroup>
          <SelectLabel>{label}</SelectLabel>
          <SelectItem value={ALL}>{allLabel}</SelectItem>
        </SelectGroup>
        <SelectSeparator />
        <SelectGroup>
          {values.map((option) => (
            <SelectItem key={option} value={option}>
              {renderLabel(option)}
            </SelectItem>
          ))}
        </SelectGroup>
      </SelectContent>
    </Select>
  )
}

export function DateRangeFilter({ context }: { context?: Context }) {
  const { filters, setFilters } = useFilters()
  return (
    <DateRangePicker
      start={filters.start_date ?? context?.filters.start_date ?? null}
      end={filters.end_date ?? context?.filters.end_date ?? null}
      explicit={Boolean(filters.start_date || filters.end_date)}
      coverage={context?.coverage}
      testPeriod={testPeriodOf(context)}
      trainPeriod={trainPeriodOf(context)}
      onChange={(start_date, end_date) => setFilters({ start_date, end_date })}
    />
  )
}

type Period = { start_date: string; end_date: string }

/** Engine screens (stored AI-engine results) also report the evaluation period. */
export function testPeriodOf(context?: Context) {
  return (context as (Context & { test_period?: Period }) | undefined)?.test_period
}

/** Engine screens also report the historical (training) period. */
export function trainPeriodOf(context?: Context) {
  return (context as (Context & { train_period?: Period }) | undefined)?.train_period
}

/**
 * Period picker with presets. Controlled: `onChange(null, null)` restores the
 * backend's default period (the last 30 days of data).
 */
export function DateRangePicker({
  start,
  end,
  explicit,
  coverage,
  testPeriod,
  trainPeriod,
  onChange,
  className,
}: {
  start: string | null
  end: string | null
  explicit: boolean
  coverage?: Context["coverage"]
  testPeriod?: Period
  trainPeriod?: Period
  onChange: (start: string | null, end: string | null) => void
  className?: string
}) {
  const [open, setOpen] = React.useState(false)
  const coverageStart = coverage?.start_date
  const coverageEnd = coverage?.end_date
  const [draft, setDraft] = React.useState<DateRange | undefined>()

  const onOpenChange = (next: boolean) => {
    if (next) setDraft(start && end ? { from: parseISO(start), to: parseISO(end) } : undefined)
    setOpen(next)
  }

  const apply = (from: Date, to: Date) => {
    onChange(format(from, "yyyy-MM-dd"), format(to, "yyyy-MM-dd"))
    setOpen(false)
  }

  const presets: { label: string; days?: number; full?: boolean; range?: Period }[] = [
    ...(testPeriod ? [{ label: "Test period", range: testPeriod }] : []),
    ...(trainPeriod ? [{ label: "Historical period", range: trainPeriod }] : []),
    { label: "Last 7 days", days: 7 },
    { label: "Last 14 days", days: 14 },
    { label: "Last 30 days", days: 30 },
    { label: "Last 90 days", days: 90 },
    { label: "Whole dataset", full: true },
  ]
  const applyPreset = (preset: (typeof presets)[number]) => {
    if (preset.range) return apply(parseISO(preset.range.start_date), parseISO(preset.range.end_date))
    if (!coverageEnd) return
    const last = parseISO(coverageEnd)
    let first = preset.full && coverageStart ? parseISO(coverageStart) : addDays(last, -((preset.days ?? 30) - 1))
    if (differenceInCalendarDays(last, first) >= 366) first = addDays(last, -365)
    if (coverageStart && first < parseISO(coverageStart)) first = parseISO(coverageStart)
    apply(first, last)
  }

  const label =
    start && end
      ? `${format(parseISO(start), "d MMM yyyy")} – ${format(parseISO(end), "d MMM yyyy")}`
      : "Select period"
  const tooLong = draft?.from && draft?.to && differenceInCalendarDays(draft.to, draft.from) >= 366

  return (
    <Popover open={open} onOpenChange={onOpenChange}>
      <PopoverTrigger
        render={
          <Button
            variant="outline"
            className={cn("h-9 justify-start bg-card font-medium", explicit && "border-primary/60 bg-primary/5", className)}
            aria-label="Period"
          />
        }
      >
        <CalendarIcon data-icon="inline-start" />
        {label}
        {!explicit && <span className="text-muted-foreground">(default)</span>}
      </PopoverTrigger>
      <PopoverContent className="w-auto p-0" align="start">
        <div className="flex flex-col sm:flex-row">
          <div className="flex flex-row flex-wrap gap-1 border-b p-2 sm:w-36 sm:flex-col sm:border-r sm:border-b-0">
            {presets.map((preset) => (
              <Button key={preset.label} variant="ghost" size="sm" className="justify-start" onClick={() => applyPreset(preset)} disabled={!coverageEnd}>
                {preset.label}
              </Button>
            ))}
            {explicit && (
              <Button
                variant="ghost"
                size="sm"
                className="justify-start text-muted-foreground"
                onClick={() => {
                  onChange(null, null)
                  setOpen(false)
                }}
              >
                Default (30 days)
              </Button>
            )}
          </div>
          <div className="flex flex-col">
            <Calendar
              mode="range"
              numberOfMonths={2}
              selected={draft}
              onSelect={setDraft}
              defaultMonth={draft?.from ?? (coverageEnd ? addDays(parseISO(coverageEnd), -30) : undefined)}
              startMonth={coverageStart ? parseISO(coverageStart) : undefined}
              endMonth={coverageEnd ? addDays(parseISO(coverageEnd), 31) : undefined}
            />
            <div className="flex items-center justify-between gap-2 border-t p-2 text-xs text-muted-foreground">
              <span>
                {coverageStart && coverageEnd
                  ? `Data available ${format(parseISO(coverageStart), "d MMM")} – ${format(parseISO(coverageEnd), "d MMM yyyy")}`
                  : "No data coverage yet"}
                {tooLong && <span className="block text-destructive">Select at most 366 days</span>}
              </span>
              <Button size="sm" disabled={!draft?.from || Boolean(tooLong)} onClick={() => draft?.from && apply(draft.from, draft.to ?? draft.from)}>
                Apply
              </Button>
            </div>
          </div>
        </div>
      </PopoverContent>
    </Popover>
  )
}

/**
 * Global filters shared by every screen. `hide` removes filters that make no
 * sense on a given screen (e.g. merchant on the merchant-detail page).
 */
export function FilterBar({ context, hide = [] }: { context?: Context; hide?: FilterKey[] }) {
  const api = useApi()
  const { filters, setFilters, resetFilters } = useFilters()
  // Options are scoped by period and split only, so choosing one value never hides its alternatives.
  const optionScope = {
    start_date: filters.start_date ?? null,
    end_date: filters.end_date ?? null,
    source_split: filters.source_split ?? null,
  }
  const options = useQuery({
    queryKey: ["filters", optionScope],
    queryFn: ({ signal }) => api.filterOptions(optionScope, signal),
    staleTime: 60_000,
  })
  const o = options.data
  const active = countActive(filters, hide)
  const show = (key: FilterKey) => !hide.includes(key)

  return (
    <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Filters">
      <DateRangeFilter context={context ?? o?.context} />
      {show("merchant_id") && (
        <FilterSelect
          label="Merchant"
          allLabel="All merchants"
          value={filters.merchant_id}
          options={o?.merchant_ids ?? []}
          onChange={(v) => setFilters({ merchant_id: v })}
          disabled={options.isPending}
        />
      )}
      {show("merchant_category") && (
        <FilterSelect
          label="Category"
          allLabel="All categories"
          value={filters.merchant_category}
          options={o?.merchant_categories ?? []}
          onChange={(v) => setFilters({ merchant_category: v })}
          disabled={options.isPending}
        />
      )}
      {show("payment_channel") && (
        <FilterSelect
          label="Payment channel"
          allLabel="All channels"
          value={filters.payment_channel}
          options={o?.payment_channels ?? []}
          onChange={(v) => setFilters({ payment_channel: v })}
          disabled={options.isPending}
        />
      )}
      {show("transaction_status") && (
        <FilterSelect
          label="Status"
          allLabel="All statuses"
          value={filters.transaction_status}
          options={o?.transaction_statuses ?? []}
          onChange={(v) => setFilters({ transaction_status: v })}
          disabled={options.isPending}
          className="min-w-32"
        />
      )}
      {show("source_split") && (
        <FilterSelect
          label="Data split"
          allLabel="All data splits"
          value={filters.source_split}
          options={["train", "test", "live"]}
          renderLabel={(v) => SPLIT_LABEL[v as SourceSplit] ?? v}
          onChange={(v) => setFilters({ source_split: v })}
          className="min-w-32"
        />
      )}
      {active > 0 && (
        <Button variant="ghost" size="sm" onClick={() => resetFilters(hide)}>
          <FilterXIcon data-icon="inline-start" />
          Reset
          <Badge variant="secondary" className="ml-0.5">
            {active}
          </Badge>
        </Button>
      )}
      {options.isError && <span className="text-xs text-destructive">Filter values unavailable</span>}
    </div>
  )
}

/** Small removable chips summarising active filters (used in page headers). */
export function ActiveFilterChips({ hide = [] }: { hide?: FilterKey[] }) {
  const { filters, setFilters } = useFilters()
  const entries = (Object.entries(filters) as [FilterKey, string][]).filter(
    ([key, value]) => value && !hide.includes(key) && key !== "start_date" && key !== "end_date"
  )
  if (!entries.length) return null
  return (
    <div className="flex flex-wrap gap-1.5">
      {entries.map(([key, value]) => (
        <Badge key={key} variant="outline" className="gap-1 pr-1">
          <span className="text-muted-foreground">{key.replace(/_/g, " ")}:</span> {value}
          <button
            type="button"
            className="rounded-full p-0.5 hover:bg-muted"
            aria-label={`Remove ${key} filter`}
            onClick={() => setFilters({ [key]: null })}
          >
            <XIcon className="size-3" />
          </button>
        </Badge>
      ))}
    </div>
  )
}
