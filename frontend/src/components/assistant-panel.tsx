import { useQuery } from "@tanstack/react-query"
import {
  ArrowUpIcon,
  LoaderIcon,
  MessageCircleIcon,
  RotateCcwIcon,
} from "lucide-react"
import * as React from "react"
import { Link } from "react-router"

import { ResizeHandle, usePanelWidth } from "@/components/panel-resize"
import { Button } from "@/components/ui/button"
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
  SheetTrigger,
} from "@/components/ui/sheet"
import type {
  AssistantEvidence,
  AssistantReply,
  ChatMessage,
} from "@/lib/assistant-types"
import { useApi } from "@/lib/auth"

type Exchange = { question: string; reply: AssistantReply }
const EXAMPLES = [
  "Which merchants have the highest declined rate?",
  "Show the most critical operational anomalies.",
  "Quel est le montant total par canal de paiement ?",
  "Chhal kayen de transactions par commerçant ?",
]

function EvidenceTable({ evidence }: { evidence: AssistantEvidence }) {
  return (
    <section
      className="mt-3 overflow-hidden rounded-lg border"
      aria-label={`Supporting results ${evidence.id}`}
    >
      <div className="max-h-72 overflow-auto">
        <table className="w-full text-left text-xs">
          <caption className="sr-only">
            Database results · {evidence.id}
          </caption>
          <thead className="sticky top-0 bg-muted">
            <tr>
              {evidence.columns.map((column, i) => (
                <th key={i} className="px-3 py-2 font-medium whitespace-nowrap">
                  {column.replaceAll("_", " ")}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {evidence.rows.map((row, i) => (
              <tr key={i} className="border-t">
                {row.map((value, j) => (
                  <td
                    key={j}
                    className="max-w-80 min-w-20 px-3 py-2 align-top break-words tabular-nums"
                  >
                    {value === null ? "—" : String(value)}
                  </td>
                ))}
              </tr>
            ))}
            {!evidence.rows.length && (
              <tr>
                <td
                  colSpan={evidence.columns.length}
                  className="px-3 py-3 text-muted-foreground"
                >
                  No matching rows.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
      {evidence.truncated && (
        <p className="border-t px-3 py-2 text-xs text-muted-foreground">
          Results are truncated. Ask a narrower question to see more detail.
        </p>
      )}
      <details className="border-t px-3 py-2">
        <summary className="cursor-pointer text-xs font-medium">
          Executed read-only SQL
        </summary>
        <pre className="mt-2 max-h-56 overflow-auto text-xs break-words whitespace-pre-wrap">
          {evidence.sql}
        </pre>
      </details>
    </section>
  )
}

function Answer({
  reply,
  onNavigate,
}: {
  reply: AssistantReply
  onNavigate: () => void
}) {
  const meta = reply.freshness
  return (
    <div className="min-w-0 rounded-xl border bg-card p-4">
      <p className="mb-2 text-xs font-medium text-muted-foreground">
        {reply.status === "refused"
          ? "Outside assistant scope"
          : reply.status === "clarification"
            ? "A little more detail"
            : "Dashboard assistant"}
      </p>
      <p dir="auto" className="leading-relaxed break-words whitespace-pre-wrap">
        {reply.answer}
      </p>
      {reply.scope && (
        <p dir="auto" className="mt-3 text-xs text-muted-foreground">
          Scope: {reply.scope} · Africa/Algiers
        </p>
      )}
      {reply.evidence.map((evidence) => (
        <EvidenceTable key={evidence.id} evidence={evidence} />
      ))}
      {Object.keys(meta).length > 0 && (
        <details className="mt-3 text-xs text-muted-foreground">
          <summary className="cursor-pointer">
            Data coverage and freshness
          </summary>
          <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 break-words">
            <dt>Activity coverage</dt>
            <dd>
              {meta.coverage_start ?? "No activity"} –{" "}
              {meta.coverage_end ?? "No activity"}
            </dd>
            <dt>Last processed</dt>
            <dd>{meta.last_processed_at ?? "Unavailable"}</dd>
            <dt>Last published</dt>
            <dd>{meta.last_published_at ?? "Unavailable"}</dd>
            <dt>Pending publication</dt>
            <dd>{meta.pending_publications ?? "Unavailable"}</dd>
            <dt>Detection through</dt>
            <dd>
              {meta.detection_completed_through ?? "Detection unavailable"}
            </dd>
            <dt>Detection run</dt>
            <dd>{meta.detection_run_id ?? "Unavailable"}</dd>
          </dl>
        </details>
      )}
      {reply.links.length > 0 && (
        <div className="mt-3 flex flex-wrap gap-3 text-xs">
          {reply.links.map((link) => (
            <Link
              key={link.href}
              to={link.href}
              onClick={onNavigate}
              className="underline underline-offset-4"
            >
              {link.label}
            </Link>
          ))}
        </div>
      )}
    </div>
  )
}

// Same drag-to-resize behaviour as the transaction panel; the width is remembered separately.
const PANEL_SIZE = {
  storageKey: "satim.assistant-panel-width",
  defaultWidth: 480,
  minWidth: 360,
}

/** Mounted above routed pages: history survives navigation and never enters browser storage. */
export function AssistantPanel() {
  const api = useApi()
  const [open, setOpen] = React.useState(false)
  const [width, setWidth] = usePanelWidth(PANEL_SIZE)
  const [question, setQuestion] = React.useState("")
  const [exchanges, setExchanges] = React.useState<Exchange[]>([])
  const [busy, setBusy] = React.useState(false)
  const [error, setError] = React.useState("")
  const controller = React.useRef<AbortController | null>(null)
  const bottom = React.useRef<HTMLDivElement>(null)
  const status = useQuery({
    queryKey: ["assistant-status"],
    queryFn: ({ signal }) => api.assistantStatus(signal),
    enabled: open,
    retry: false,
    staleTime: 30_000,
  })

  React.useEffect(() => () => controller.current?.abort(), [])
  React.useEffect(() => {
    if (open) bottom.current?.scrollIntoView({ behavior: "smooth" })
  }, [exchanges, busy, open])

  const reset = () => {
    controller.current?.abort()
    controller.current = null
    setExchanges([])
    setQuestion("")
    setError("")
    setBusy(false)
  }

  const send = async (text = question) => {
    if (!text.trim() || busy || !status.data?.available) return
    const request = new AbortController()
    controller.current = request
    setBusy(true)
    setError("")
    const history: ChatMessage[] = exchanges
      .filter(({ reply }) => reply.status !== "refused")
      .slice(-6)
      .flatMap(({ question: content, reply }) => [
        { role: "user" as const, content },
        { role: "assistant" as const, content: reply.answer },
      ])
    // Fit the backend's byte budget without slicing messages or breaking exchanges.
    while (new TextEncoder().encode(JSON.stringify(history)).length > 24_576)
      history.splice(0, 2)
    try {
      const reply = await api.askAssistant(text.trim(), history, request.signal)
      if (controller.current !== request) return
      // Restricted questions are not echoed into the transcript or later provider context.
      setExchanges((current) =>
        [
          ...current,
          {
            question:
              reply.status === "refused" ? "Restricted question" : text.trim(),
            reply,
          },
        ].slice(-30)
      )
      setQuestion("")
    } catch (failure) {
      if (!request.signal.aborted)
        setError(
          failure instanceof Error
            ? failure.message
            : "Assistant unavailable. Try again."
        )
    } finally {
      if (controller.current === request) {
        controller.current = null
        setBusy(false)
      }
    }
  }

  return (
    <Sheet open={open} onOpenChange={setOpen}>
      <SheetTrigger
        render={<Button variant="outline" size="sm" className="h-9" />}
      >
        <MessageCircleIcon />
        <span className="hidden sm:inline">Ask the dashboard</span>
        <span className="sr-only sm:hidden">Ask the dashboard</span>
      </SheetTrigger>
      <SheetContent
        className="gap-0 overflow-visible data-[side=right]:w-full data-[side=right]:sm:w-(--panel-w) data-[side=right]:sm:max-w-none"
        style={{ ["--panel-w" as string]: `${width}px` }}
      >
        <ResizeHandle width={width} onResize={setWidth} {...PANEL_SIZE} />
        <SheetHeader className="shrink-0 border-b pr-12">
          <SheetTitle>Ask the dashboard</SheetTitle>
          <SheetDescription>
            Read-only payment activity and operational anomalies. English ·
            Français · Darija.
          </SheetDescription>
        </SheetHeader>
        <div className="flex shrink-0 items-center justify-between gap-3 border-b px-4 py-3">
          <p className="text-xs text-muted-foreground">
            Own chat scope · all history by default
            <br />
            Dashboard filters do not apply. Chats clear on reload.
          </p>
          <Button size="sm" variant="ghost" onClick={reset}>
            <RotateCcwIcon />
            New chat
          </Button>
        </div>
        <div
          className="min-h-0 flex-1 space-y-4 overflow-y-auto p-4"
          role="log"
          aria-label="Assistant conversation"
          aria-live="polite"
          aria-busy={busy}
        >
          {status.isPending && (
            <p className="flex items-center gap-2 text-muted-foreground">
              <LoaderIcon className="size-4 animate-spin" />
              Checking assistant availability…
            </p>
          )}
          {(status.isError || status.data?.available === false) && (
            <div className="rounded-lg border p-4">
              <p className="text-sm">
                {status.data?.message ??
                  "Assistant availability could not be checked."}
              </p>
              <Button
                variant="outline"
                size="sm"
                className="mt-3"
                onClick={() => status.refetch()}
              >
                Check again
              </Button>
            </div>
          )}
          {!exchanges.length && status.data?.available && (
            <div className="py-4">
              <p className="mb-3 text-sm text-muted-foreground">
                Ask a question about the data. Every verified answer includes
                its supporting results.
              </p>
              <div className="flex flex-col gap-2">
                {EXAMPLES.map((example) => (
                  <button
                    key={example}
                    onClick={() => setQuestion(example)}
                    className="rounded-lg border p-3 text-left text-sm transition-colors hover:bg-muted"
                  >
                    {example}
                  </button>
                ))}
              </div>
            </div>
          )}
          {exchanges.map(({ question: asked, reply }, i) => (
            <div key={i} className="space-y-2">
              <p
                dir="auto"
                className="ml-8 rounded-xl bg-muted px-4 py-3 break-words"
              >
                {asked}
              </p>
              <Answer reply={reply} onNavigate={() => setOpen(false)} />
            </div>
          ))}
          {busy && (
            <p
              className="flex items-center gap-2 text-sm text-muted-foreground"
              role="status"
            >
              <LoaderIcon className="size-4 animate-spin" />
              Checking the question and querying available evidence…
            </p>
          )}
          {error && (
            <p
              role="alert"
              className="rounded-lg border border-destructive/30 p-3 text-sm"
            >
              {error} Your question is below; you can retry.
            </p>
          )}
          <div ref={bottom} />
        </div>
        <form
          className="shrink-0 border-t p-4"
          onSubmit={(event) => {
            event.preventDefault()
            void send()
          }}
        >
          <label htmlFor="assistant-question" className="sr-only">
            Your question
          </label>
          <div className="flex items-end gap-2">
            <textarea
              id="assistant-question"
              dir="auto"
              value={question}
              onChange={(event) => setQuestion(event.target.value)}
              maxLength={2000}
              rows={3}
              disabled={busy || !status.data?.available}
              placeholder="Ask about activity, a merchant or an anomaly…"
              className="min-w-0 flex-1 resize-none rounded-lg border bg-background p-3 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50"
            />
            <Button
              type="submit"
              size="icon"
              disabled={busy || !question.trim() || !status.data?.available}
              aria-label="Send question"
            >
              {busy ? <LoaderIcon className="animate-spin" /> : <ArrowUpIcon />}
            </Button>
          </div>
          <p className="mt-2 text-xs text-muted-foreground">
            {question.length}/2000 · Session-only conversation · Gemini
          </p>
        </form>
      </SheetContent>
    </Sheet>
  )
}
