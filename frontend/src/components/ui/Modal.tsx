import { useEffect, useRef, type ReactNode } from 'react'
import { X } from 'lucide-react'
import { cn } from '../../lib/utils'

const FOCUSABLE =
  'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'

interface ModalProps {
  open: boolean
  onClose: () => void
  /** id of the element that names the dialog (usually its heading). */
  labelledBy: string
  /** False while an action that cannot be undone is running: close, Escape are blocked. */
  canClose?: boolean
  /** Change it when the dialog swaps its content (e.g. sign-in to sign-up) to refocus. */
  contentKey?: string
  children: ReactNode
  className?: string
}

/**
 * Accessible dialog: role="dialog", focus moves in and is trapped, Escape closes, page scroll
 * is locked, focus returns to the opener on close. Scrolls inside on short screens.
 */
export function Modal({
  open,
  onClose,
  labelledBy,
  canClose = true,
  contentKey,
  children,
  className,
}: ModalProps) {
  const panelRef = useRef<HTMLDivElement>(null)
  const closeRef = useRef({ onClose, canClose })
  useEffect(() => {
    closeRef.current = { onClose, canClose }
  }, [onClose, canClose])

  // Move focus into new content when the dialog switches views.
  useEffect(() => {
    if (!open || contentKey === undefined) return
    const panel = panelRef.current
    if (panel && !panel.contains(document.activeElement)) {
      panel
        .querySelector<HTMLElement>(
          'input:not([disabled]), textarea:not([disabled])',
        )
        ?.focus()
    }
  }, [open, contentKey])

  useEffect(() => {
    if (!open) return
    const opener = document.activeElement as HTMLElement | null
    const previousOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'

    const panel = panelRef.current
    if (panel && !panel.contains(document.activeElement)) {
      const target =
        panel.querySelector<HTMLElement>(
          'input:not([disabled]), textarea:not([disabled])',
        ) ?? panel.querySelector<HTMLElement>(FOCUSABLE)
      target?.focus()
    }

    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        if (closeRef.current.canClose) {
          event.preventDefault()
          closeRef.current.onClose()
        }
        return
      }
      if (event.key !== 'Tab' || !panelRef.current) return
      const items = Array.from(
        panelRef.current.querySelectorAll<HTMLElement>(FOCUSABLE),
      )
      if (items.length === 0) return
      const first = items[0]
      const last = items[items.length - 1]
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault()
        last?.focus()
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault()
        first?.focus()
      }
    }
    document.addEventListener('keydown', onKeyDown)

    return () => {
      document.removeEventListener('keydown', onKeyDown)
      document.body.style.overflow = previousOverflow
      if (opener && document.contains(opener)) opener.focus()
    }
  }, [open])

  if (!open) return null

  return (
    <div className="fixed inset-0 z-50 overflow-y-auto overscroll-contain bg-ink/45 backdrop-blur-[2px]">
      <div className="flex min-h-full items-end justify-center p-3 sm:items-center sm:p-6">
        <div
          ref={panelRef}
          role="dialog"
          aria-modal="true"
          aria-labelledby={labelledBy}
          className={cn(
            'relative w-full max-w-md rounded-2xl border border-line bg-surface p-6 shadow-pop sm:p-8',
            className,
          )}
        >
          {children}
          <button
            type="button"
            onClick={onClose}
            disabled={!canClose}
            aria-label="Close dialog"
            className="cursor-pointer absolute top-3 right-3 flex h-9 w-9 items-center justify-center rounded-lg text-ink-faint transition-colors hover:bg-sand hover:text-ink disabled:cursor-not-allowed disabled:opacity-40"
          >
            <X className="h-4.5 w-4.5" aria-hidden />
          </button>
        </div>
      </div>
    </div>
  )
}

/** Standard dialog heading block. */
export function ModalHeader({
  id,
  title,
  description,
  icon,
}: {
  id: string
  title: string
  description?: ReactNode
  icon?: ReactNode
}) {
  return (
    <div className="mb-6 pr-8">
      {icon && (
        <div className="mb-4 flex h-11 w-11 items-center justify-center rounded-xl bg-brand-50 text-brand-600 [&>svg]:h-5 [&>svg]:w-5">
          {icon}
        </div>
      )}
      <h2
        id={id}
        className="text-xl font-bold tracking-tight text-ink sm:text-2xl"
      >
        {title}
      </h2>
      {description && (
        <p className="mt-1.5 text-sm leading-relaxed text-ink-muted">
          {description}
        </p>
      )}
    </div>
  )
}
