// Resizable side panels (sheets opening from the right): a remembered width and a drag
// handle on the panel's left edge. Shared by the transaction panel and the assistant.

import { GripVerticalIcon } from "lucide-react"
import * as React from "react"

interface PanelSize {
  /** localStorage key; each panel remembers its own width. */
  storageKey: string
  defaultWidth: number
  minWidth: number
}

function readWidth({ storageKey, defaultWidth, minWidth }: PanelSize) {
  try {
    const value = Number(localStorage.getItem(storageKey))
    return value >= minWidth ? value : defaultWidth
  } catch {
    return defaultWidth
  }
}

/** Panel width in pixels, clamped to the viewport and remembered per browser. */
export function usePanelWidth(size: PanelSize) {
  const { storageKey, minWidth } = size
  const [width, setWidth] = React.useState(() => readWidth(size))
  const save = React.useCallback(
    (value: number) => {
      const next = Math.round(
        Math.max(minWidth, Math.min(value, window.innerWidth * 0.92))
      )
      setWidth(next)
      try {
        localStorage.setItem(storageKey, String(next))
      } catch {
        // not remembered in private mode
      }
    },
    [storageKey, minWidth]
  )
  return [width, save] as const
}

/** Drag handle on the panel's left edge (mouse, touch and keyboard). */
export function ResizeHandle({
  width,
  onResize,
  minWidth,
  defaultWidth,
}: {
  width: number
  onResize: (width: number) => void
  minWidth: number
  defaultWidth: number
}) {
  const [dragging, setDragging] = React.useState(false)
  return (
    <div
      role="separator"
      aria-orientation="vertical"
      aria-label="Resize panel: drag, or use the left and right arrow keys. Double-click to reset."
      aria-valuenow={width}
      aria-valuemin={minWidth}
      tabIndex={0}
      title="Drag to resize · double-click to reset"
      className="group/resize absolute inset-y-0 left-0 z-10 hidden w-4 -translate-x-1/2 cursor-col-resize touch-none items-center justify-center outline-none select-none sm:flex"
      onPointerDown={(event) => {
        event.preventDefault()
        event.currentTarget.setPointerCapture(event.pointerId)
        setDragging(true)
      }}
      onPointerMove={(event) => {
        if (dragging) onResize(window.innerWidth - event.clientX)
      }}
      onPointerUp={(event) => {
        event.currentTarget.releasePointerCapture(event.pointerId)
        setDragging(false)
      }}
      onDoubleClick={() => onResize(defaultWidth)}
      onKeyDown={(event) => {
        if (event.key === "ArrowLeft") onResize(width + 40)
        if (event.key === "ArrowRight") onResize(width - 40)
      }}
    >
      <span
        className={`h-full w-0.5 transition-colors group-hover/resize:bg-primary group-focus-visible/resize:bg-primary ${dragging ? "bg-primary" : "bg-transparent"}`}
      />
      <span className="absolute top-1/2 flex h-10 w-4 -translate-y-1/2 items-center justify-center rounded-md border bg-popover text-muted-foreground shadow-sm group-hover/resize:text-foreground">
        <GripVerticalIcon className="size-3.5" />
      </span>
    </div>
  )
}
