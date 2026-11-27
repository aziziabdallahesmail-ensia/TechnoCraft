import { useQuery } from "@tanstack/react-query"
import { CopyIcon, StoreIcon } from "lucide-react"
import { Link } from "react-router"

import { QualityFlags, StatusBadge } from "@/components/badges"
import { ErrorState } from "@/components/states"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Separator } from "@/components/ui/separator"
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet"
import { Skeleton } from "@/components/ui/skeleton"
import { useApi } from "@/lib/auth"
import { SPLIT_LABEL, useFilterLink } from "@/lib/filters"
import { displayKey, fmtAmount, fmtDateTime, humanize } from "@/lib/format"

function Row({
  label,
  children,
}: {
  label: string
  children: React.ReactNode
}) {
  return (
    <div className="grid grid-cols-[9rem_1fr] items-start gap-2 py-1.5 text-sm">
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="min-w-0 break-words">{children}</dd>
    </div>
  )
}

/** Transaction detail panel: processing outcome, quality flags, and computed features. */
export function TransactionSheet({
  id,
  onClose,
}: {
  id: number | null
  onClose: () => void
}) {
  const api = useApi()
  const link = useFilterLink()
  const detail = useQuery({
    queryKey: ["transaction", id],
    queryFn: ({ signal }) => api.transaction(id as number, signal),
    enabled: id !== null,
    retry: (count, error) =>
      (error as { kind?: string }).kind !== "not_found" && count < 2,
  })
  const features = useQuery({
    queryKey: ["transaction-features", id],
    queryFn: ({ signal }) => api.transactionFeatures(id as number, signal),
    enabled: id !== null && detail.isSuccess,
    retry: false,
  })
  const tx = detail.data?.transaction
  const detection = useQuery({
    queryKey: ["transaction-detection", id],
    queryFn: ({ signal }) => api.transactionDetection(id as number, signal),
    enabled: id !== null && detail.isSuccess,
    refetchInterval: 30_000,
  })

  return (
    <Sheet open={id !== null} onOpenChange={(open) => !open && onClose()}>
      <SheetContent className="w-full gap-0 overflow-y-auto sm:max-w-lg">
        <SheetHeader className="border-b">
          <SheetTitle>Transaction #{id}</SheetTitle>
          <SheetDescription>
            Processing outcome, data quality and merchant-day detection.
          </SheetDescription>
        </SheetHeader>
        <div className="flex flex-col gap-5 p-4">
          {detail.isPending && <Skeleton className="h-64 w-full" />}
          {detail.isError && (
            <ErrorState
              error={detail.error}
              onRetry={() => detail.refetch()}
              compact
            />
          )}
          {detail.data && (
            <>
              <section>
                <h3 className="mb-1 text-sm font-medium">Processing</h3>
                <dl>
                  <Row label="State">
                    <Badge
                      variant={
                        detail.data.processing_state === "quarantined"
                          ? "destructive"
                          : "secondary"
                      }
                    >
                      {humanize(detail.data.processing_state)}
                    </Badge>
                  </Row>
                  {detail.data.is_duplicate && (
                    <Row label="Duplicate of">
                      Exact repeat of canonical record{" "}
                      <span className="font-mono">
                        #{detail.data.canonical_id}
                      </span>
                      ; counted once in all metrics.
                    </Row>
                  )}
                  {detail.data.reason && (
                    <Row label="Reason">{humanize(detail.data.reason)}</Row>
                  )}
                  <Row label="Pipeline version">{detail.data.version}</Row>
                </dl>
              </section>
              {tx ? (
                <section>
                  <h3 className="mb-1 text-sm font-medium">Transaction</h3>
                  <dl>
                    <Row label="Merchant">
                      <Link
                        className="inline-flex items-center gap-1 font-medium underline decoration-primary decoration-2 underline-offset-4 hover:decoration-foreground"
                        to={link(
                          `/merchants/${encodeURIComponent(tx.merchant_id)}`
                        )}
                      >
                        <StoreIcon className="size-3.5" />
                        {tx.merchant_id}
                      </Link>
                    </Row>
                    <Row label="Time (Algiers)">
                      {fmtDateTime(tx.timestamp)}
                    </Row>
                    <Row label="Amount">
                      <span className="font-mono tabular-nums">
                        {fmtAmount(tx.amount)}
                      </span>
                    </Row>
                    <Row label="Status">
                      <StatusBadge status={tx.transaction_status} />
                    </Row>
                    <Row label="Channel">{displayKey(tx.payment_channel)}</Row>
                    <Row label="Category">
                      {displayKey(tx.merchant_category)}
                    </Row>
                    <Row label="Data split">{SPLIT_LABEL[tx.source_split]}</Row>
                    <Row label="Publication">
                      {humanize(tx.processing_state)}
                    </Row>
                  </dl>
                </section>
              ) : (
                <p className="text-sm text-muted-foreground">
                  This record was not admitted into the clean dataset, so no
                  transaction values are shown.
                </p>
              )}
              <section>
                <h3 className="mb-2 text-sm font-medium">Data quality</h3>
                <QualityFlags flags={detail.data.quality_flags} />
              </section>
              <Separator />
              <section>
                <h3 className="mb-2 text-sm font-medium">
                  Merchant-day detection
                </h3>
                <p className="mb-2 text-xs text-muted-foreground">
                  The model evaluates the merchant’s completed day in Algiers.
                  This record contributes to that daily result.
                </p>
                {detection.isPending && <Skeleton className="h-10 w-full" />}
                {detection.isError && (
                  <p className="text-sm text-muted-foreground">
                    Detection status unavailable.
                  </p>
                )}
                {detection.data && (
                  <Badge variant="outline">
                    {humanize(detection.data.state)}
                  </Badge>
                )}
                {detection.data?.state === "awaiting_day_close" && (
                  <p className="mt-2 text-sm">
                    Evaluation begins shortly after midnight in Algiers.
                  </p>
                )}
                {detection.data?.result && (
                  <p className="mt-2 text-sm">
                    {detection.data.result.is_anomaly
                      ? "Unusual activity detected"
                      : "No anomaly detected"}{" "}
                    · Score {Math.round(detection.data.result.score * 100)}/100
                  </p>
                )}
                {detection.data?.result?.episode_id && (
                  <Link
                    className="mt-2 block text-sm underline"
                    to={`/anomalies/${encodeURIComponent(detection.data.result.episode_id)}`}
                  >
                    View the merchant-day episode
                  </Link>
                )}
              </section>
              <Separator />
              <section>
                <div className="mb-2 flex items-center justify-between">
                  <h3 className="text-sm font-medium">
                    Transaction features (Feast online store)
                  </h3>
                  {features.data?.features && (
                    <Button
                      variant="ghost"
                      size="icon-xs"
                      aria-label="Copy features as JSON"
                      onClick={() =>
                        navigator.clipboard?.writeText(
                          JSON.stringify(features.data?.features, null, 2)
                        )
                      }
                    >
                      <CopyIcon />
                    </Button>
                  )}
                </div>
                {features.isPending && <Skeleton className="h-24 w-full" />}
                {features.isError && (
                  <p className="text-sm text-muted-foreground">
                    Features are unavailable for this record right now.
                  </p>
                )}
                {features.data && !features.data.features && (
                  <p className="text-sm text-muted-foreground">
                    Features are not published yet for this record.
                  </p>
                )}
                {features.data?.features && (
                  <div className="grid grid-cols-1 gap-x-4 gap-y-1 rounded-lg border p-3 font-mono text-xs sm:grid-cols-2">
                    {Object.entries(features.data.features).map(
                      ([name, value]) => (
                        <div
                          key={name}
                          className={`flex justify-between gap-2 ${value === 0 ? "text-muted-foreground/60" : ""}`}
                        >
                          <span className="break-all" title={name}>
                            {name}
                          </span>
                          <span className="tabular-nums">
                            {typeof value === "number"
                              ? Number(value.toFixed(4))
                              : String(value)}
                          </span>
                        </div>
                      )
                    )}
                  </div>
                )}
              </section>
            </>
          )}
        </div>
      </SheetContent>
    </Sheet>
  )
}
