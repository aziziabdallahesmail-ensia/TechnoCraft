import { keepPreviousData, useQuery } from "@tanstack/react-query"
import { SearchIcon, StoreIcon, XIcon } from "lucide-react"
import * as React from "react"
import { useNavigate } from "react-router"

import { PageHeader } from "@/components/app-shell"
import { FilterBar } from "@/components/filter-bar"
import { EmptyState, ErrorState, StaleBanner, TableSkeleton } from "@/components/states"
import { downloadCsv, ExportButton, Pager, rowProps, SortableHead } from "@/components/table-tools"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { useApi } from "@/lib/auth"
import { useFilterLink, useFilters, useUrlState } from "@/lib/filters"
import { displayKey, fmtAmount, fmtDate, fmtDateTime, fmtInt, fmtPercent } from "@/lib/format"

type SortKey = "merchant_id" | "transaction_count" | "total_amount" | "last_transaction_at"

export function MerchantsPage() {
  const api = useApi()
  const { filters } = useFilters()
  const link = useFilterLink()
  const navigate = useNavigate()
  const [q, setQ] = useUrlState<string>("q", "")
  const [draft, setDraft] = React.useState(q)
  const [sortBy, setSortBy] = useUrlState<SortKey>("sort", "transaction_count")
  const [order, setOrder] = useUrlState<"asc" | "desc">("order", "desc")
  const [pageText, setPage] = useUrlState<string>("page", "1")
  const [sizeText, setSize] = useUrlState<string>("size", "25")
  const page = Math.max(1, Number(pageText) || 1)
  const size = Number(sizeText) || 25

  // Debounced search keeps typing responsive and avoids a request per keystroke.
  React.useEffect(() => {
    const id = setTimeout(() => {
      if (draft.trim() !== q) setQ(draft.trim() || null, { resetPage: true })
    }, 300)
    return () => clearTimeout(id)
  }, [draft, q, setQ])

  const query = useQuery({
    queryKey: ["merchants", filters, q, sortBy, order, page, size],
    queryFn: ({ signal }) =>
      api.merchants(filters, { q: q || undefined, sort_by: sortBy, order, limit: size, offset: (page - 1) * size }, signal),
    placeholderData: keepPreviousData,
  })
  const data = query.data
  const open = (id: string) => navigate(link(`/merchants/${encodeURIComponent(id)}`, { merchant_id: null }))

  return (
    <>
      <PageHeader
        title="Merchants"
        description={data ? `${fmtInt(data.total)} merchants · activity ${fmtDate(data.context.filters.start_date)} – ${fmtDate(data.context.filters.end_date)}` : "Merchant directory"}
        actions={
          <ExportButton
            disabled={!data?.items.length}
            onClick={() =>
              data &&
              downloadCsv(
                "merchants.csv",
                data.items.map((m) => ({
                  merchant_id: m.merchant_id,
                  transactions: m.transaction_count,
                  total_amount: m.total_amount,
                  average_amount: m.average_amount,
                  declined_count: m.declined_count,
                  declined_rate: m.declined_rate,
                  categories: m.merchant_categories,
                  channels: m.payment_channels,
                  last_transaction_at: m.last_transaction_at,
                }))
              )
            }
          />
        }
      >
        <FilterBar context={data?.context} hide={["merchant_id"]} />
      </PageHeader>
      <Card>
        <CardContent className="flex flex-col gap-3">
          <div className="relative max-w-sm">
            <SearchIcon className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground" />
            <Input value={draft} onChange={(e) => setDraft(e.target.value)} placeholder="Search merchant ID…" className="pl-8" aria-label="Search merchants" />
            {draft && (
              <Button variant="ghost" size="icon-xs" className="absolute top-1/2 right-1.5 -translate-y-1/2" onClick={() => setDraft("")} aria-label="Clear search">
                <XIcon />
              </Button>
            )}
          </div>
          <StaleBanner query={query} />
          {query.isPending ? (
            <TableSkeleton />
          ) : query.isError && !data ? (
            <ErrorState error={query.error} onRetry={() => query.refetch()} />
          ) : !data?.items.length ? (
            <EmptyState icon={StoreIcon} title="No merchants match" description={q ? `No merchant ID contains “${q}”.` : "Try removing some filters."} />
          ) : (
            <>
              <div className={query.isPlaceholderData ? "opacity-60 transition-opacity" : undefined}>
                <Table>
                  <TableHeader>
                    <TableRow>
                      <SortableHead column="merchant_id" sortBy={sortBy} order={order} onSort={(c, o) => { setSortBy(c, { resetPage: true }); setOrder(o) }}>Merchant</SortableHead>
                      <TableHead className="hidden md:table-cell">Category</TableHead>
                      <TableHead className="hidden lg:table-cell">Channels</TableHead>
                      <SortableHead column="transaction_count" className="text-right" sortBy={sortBy} order={order} onSort={(c, o) => { setSortBy(c, { resetPage: true }); setOrder(o) }}>Transactions</SortableHead>
                      <SortableHead column="total_amount" className="text-right" sortBy={sortBy} order={order} onSort={(c, o) => { setSortBy(c, { resetPage: true }); setOrder(o) }}>Value</SortableHead>
                      <TableHead className="hidden text-right sm:table-cell">Avg amount</TableHead>
                      <TableHead className="text-right">Rejection rate</TableHead>
                      <SortableHead column="last_transaction_at" className="hidden xl:table-cell" sortBy={sortBy} order={order} onSort={(c, o) => { setSortBy(c, { resetPage: true }); setOrder(o) }}>Last transaction</SortableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {data.items.map((m) => (
                      <TableRow key={m.merchant_id} {...rowProps(() => open(m.merchant_id))} aria-label={`Open merchant ${m.merchant_id}`}>
                        <TableCell className="font-medium">
                          {m.merchant_id}
                          {m.transaction_count === 0 && (
                            <Badge variant="outline" className="ml-2 text-muted-foreground">
                              inactive
                            </Badge>
                          )}
                        </TableCell>
                        <TableCell className="hidden max-w-48 truncate md:table-cell">{m.merchant_categories.map(displayKey).join(", ") || "—"}</TableCell>
                        <TableCell className="hidden lg:table-cell">
                          <div className="flex flex-wrap gap-1">
                            {m.payment_channels.length ? m.payment_channels.map((c) => <Badge key={c} variant="secondary">{displayKey(c)}</Badge>) : "—"}
                          </div>
                        </TableCell>
                        <TableCell className="text-right font-mono tabular-nums">{fmtInt(m.transaction_count)}</TableCell>
                        <TableCell className="text-right font-mono tabular-nums">{fmtAmount(m.total_amount)}</TableCell>
                        <TableCell className="hidden text-right font-mono tabular-nums sm:table-cell">{fmtAmount(m.average_amount)}</TableCell>
                        <TableCell className="text-right font-mono tabular-nums">{fmtPercent(m.declined_rate)}</TableCell>
                        <TableCell className="hidden text-muted-foreground xl:table-cell">{fmtDateTime(m.last_transaction_at)}</TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </div>
              <Pager total={data.total} page={page} pageSize={size} onPage={(p) => setPage(String(p))} onPageSize={(s) => { setSize(String(s), { resetPage: true }) }} />
            </>
          )}
        </CardContent>
      </Card>
    </>
  )
}
