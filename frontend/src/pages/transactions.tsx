import { keepPreviousData, useQuery } from "@tanstack/react-query"
import { ArrowLeftRightIcon, HashIcon } from "lucide-react"
import * as React from "react"
import { Link } from "react-router"

import { PageHeader } from "@/components/app-shell"
import { QualityFlags, StatusBadge } from "@/components/badges"
import { ActiveFilterChips, FilterBar } from "@/components/filter-bar"
import { EmptyState, ErrorState, StaleBanner, TableSkeleton } from "@/components/states"
import { downloadCsv, ExportButton, Pager, rowProps, SortableHead } from "@/components/table-tools"
import { TransactionSheet } from "@/components/transaction-sheet"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { useApi } from "@/lib/auth"
import { useFilterLink, useFilters, useUrlState } from "@/lib/filters"
import { displayKey, fmtAmount, fmtDate, fmtDateTime, fmtInt } from "@/lib/format"

type SortKey = "timestamp" | "amount" | "merchant_id" | "transaction_id"

export function TransactionsPage() {
  const api = useApi()
  const { filters } = useFilters()
  const link = useFilterLink()
  const [sortBy, setSortBy] = useUrlState<SortKey>("sort", "timestamp")
  const [order, setOrder] = useUrlState<"asc" | "desc">("order", "desc")
  const [pageText, setPage] = useUrlState<string>("page", "1")
  const [sizeText, setSize] = useUrlState<string>("size", "50")
  const [txText, setTx] = useUrlState<string>("tx", "")
  const [lookup, setLookup] = React.useState("")
  const page = Math.max(1, Number(pageText) || 1)
  const size = Number(sizeText) || 50
  const selected = txText ? Number(txText) || null : null

  const query = useQuery({
    queryKey: ["transactions", filters, sortBy, order, page, size],
    queryFn: ({ signal }) => api.transactions(filters, { sort_by: sortBy, order, limit: size, offset: (page - 1) * size }, signal),
    placeholderData: keepPreviousData,
  })
  const data = query.data
  const sort = (column: SortKey, next: "asc" | "desc") => {
    setSortBy(column, { resetPage: true })
    setOrder(next)
  }

  return (
    <>
      <PageHeader
        title="Transactions"
        description={
          data
            ? `${fmtInt(data.total)} clean transactions · ${fmtDate(data.context.filters.start_date)} – ${fmtDate(data.context.filters.end_date)} · duplicates counted once`
            : "Transaction explorer"
        }
        actions={
          <>
            <form
              className="flex items-center gap-1"
              onSubmit={(e) => {
                e.preventDefault()
                const id = Number(lookup)
                if (Number.isInteger(id) && id > 0) setTx(String(id))
              }}
            >
              <div className="relative">
                <HashIcon className="pointer-events-none absolute top-1/2 left-2 size-3.5 -translate-y-1/2 text-muted-foreground" />
                <Input
                  inputMode="numeric"
                  pattern="[0-9]*"
                  value={lookup}
                  onChange={(e) => setLookup(e.target.value.replace(/\D/g, ""))}
                  placeholder="Find by source ID"
                  className="h-7 w-40 pl-6 text-sm"
                  aria-label="Transaction source ID"
                />
              </div>
              <Button type="submit" size="sm" variant="secondary" disabled={!lookup}>
                Open
              </Button>
            </form>
            <ExportButton
              disabled={!data?.items.length}
              onClick={() =>
                data &&
                downloadCsv(
                  "transactions.csv",
                  data.items.map((t) => ({
                    transaction_id: t.transaction_id,
                    merchant_id: t.merchant_id,
                    timestamp: t.timestamp,
                    amount: t.amount,
                    payment_channel: t.payment_channel,
                    transaction_status: t.transaction_status,
                    merchant_category: t.merchant_category,
                    quality_flags: t.quality_flags,
                    source_split: t.source_split,
                  }))
                )
              }
            />
          </>
        }
      >
        <FilterBar context={data?.context} />
        <ActiveFilterChips />
      </PageHeader>
      <Card>
        <CardContent className="flex flex-col gap-3">
          <StaleBanner query={query} />
          {query.isPending ? (
            <TableSkeleton rows={10} columns={7} />
          ) : query.isError && !data ? (
            <ErrorState error={query.error} onRetry={() => query.refetch()} />
          ) : !data?.items.length ? (
            <EmptyState icon={ArrowLeftRightIcon} title="No transactions match" description="Widen the period or remove some filters." />
          ) : (
            <>
              <div className={query.isPlaceholderData ? "opacity-60 transition-opacity" : undefined}>
                <Table>
                  <TableHeader>
                    <TableRow>
                      <SortableHead column="transaction_id" sortBy={sortBy} order={order} onSort={sort}>ID</SortableHead>
                      <SortableHead column="timestamp" sortBy={sortBy} order={order} onSort={sort}>Time</SortableHead>
                      <SortableHead column="merchant_id" sortBy={sortBy} order={order} onSort={sort}>Merchant</SortableHead>
                      <SortableHead column="amount" className="text-right" sortBy={sortBy} order={order} onSort={sort}>Amount</SortableHead>
                      <TableHead>Status</TableHead>
                      <TableHead className="hidden lg:table-cell">Channel</TableHead>
                      <TableHead className="hidden xl:table-cell">Category</TableHead>
                      <TableHead>Quality</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {data.items.map((t) => (
                      <TableRow key={t.transaction_id} {...rowProps(() => setTx(String(t.transaction_id)))} aria-label={`Open transaction ${t.transaction_id}`} data-state={selected === t.transaction_id ? "selected" : undefined}>
                        <TableCell className="font-mono text-xs">#{t.transaction_id}</TableCell>
                        <TableCell className="whitespace-nowrap">{fmtDateTime(t.timestamp)}</TableCell>
                        <TableCell>
                          <Link
                            to={link(`/merchants/${encodeURIComponent(t.merchant_id)}`, { merchant_id: null })}
                            className="font-medium hover:underline"
                            onClick={(e) => e.stopPropagation()}
                          >
                            {t.merchant_id}
                          </Link>
                        </TableCell>
                        <TableCell className="text-right font-mono tabular-nums">{fmtAmount(t.amount)}</TableCell>
                        <TableCell>
                          <StatusBadge status={t.transaction_status} />
                        </TableCell>
                        <TableCell className="hidden lg:table-cell">{displayKey(t.payment_channel)}</TableCell>
                        <TableCell className="hidden max-w-48 truncate xl:table-cell">{displayKey(t.merchant_category)}</TableCell>
                        <TableCell>
                          <div className="flex items-center gap-1">
                            <QualityFlags flags={t.quality_flags} compact />
                            {t.processing_state === "pending" && <Badge variant="outline">pending</Badge>}
                          </div>
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </div>
              <Pager total={data.total} page={page} pageSize={size} onPage={(p) => setPage(String(p))} onPageSize={(s) => setSize(String(s), { resetPage: true })} sizes={[25, 50, 100, 200]} />
            </>
          )}
        </CardContent>
      </Card>
      <TransactionSheet id={selected} onClose={() => setTx(null)} />
    </>
  )
}
