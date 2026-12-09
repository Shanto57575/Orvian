import { useEffect, useRef, useState } from 'react'
import {
  CheckCircle2,
  ChevronDown,
  Clock,
  LogOut,
  MonitorX,
} from 'lucide-react'
import { useAuth } from '../../context/useAuth'
import { cn } from '../../lib/utils'
import { Alert } from '../ui/Alert'
import { Button } from '../ui/Button'

export function UserMenu() {
  const { user, logout, logoutAll, isAuthBusy, isDemo } = useAuth()
  const [isOpen, setIsOpen] = useState(false)
  const [pendingAction, setPendingAction] = useState<'one' | 'all' | null>(null)
  const [logoutError, setLogoutError] = useState<string | null>(null)
  const rootRef = useRef<HTMLDivElement>(null)
  const triggerRef = useRef<HTMLButtonElement>(null)

  // Close on Escape or a click outside, unless a sign-out is still running.
  useEffect(() => {
    if (!isOpen) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !pendingAction) {
        setIsOpen(false)
        triggerRef.current?.focus()
      }
    }
    const onPointer = (e: PointerEvent) => {
      if (!pendingAction && !rootRef.current?.contains(e.target as Node)) {
        setIsOpen(false)
      }
    }
    document.addEventListener('keydown', onKey)
    document.addEventListener('pointerdown', onPointer)
    return () => {
      document.removeEventListener('keydown', onKey)
      document.removeEventListener('pointerdown', onPointer)
    }
  }, [isOpen, pendingAction])

  if (!user) return null

  const displayName = user.full_name || user.email.split('@')[0] || user.email

  const runSignOut = async (scope: 'one' | 'all') => {
    if (pendingAction || isAuthBusy) return
    setPendingAction(scope)
    setLogoutError(null)
    try {
      await (scope === 'all' ? logoutAll() : logout())
      setIsOpen(false)
    } catch (err) {
      const detail = err instanceof Error ? `: ${err.message}` : ''
      setLogoutError(
        `Failed to sign out on the server${detail}. Your session is still active. Please try again.`,
      )
    } finally {
      setPendingAction(null)
    }
  }

  const initials = (user.full_name || user.email)
    .split(/[\s@.]+/)
    .filter(Boolean)
    .map((s) => s[0])
    .join('')
    .substring(0, 2)
    .toUpperCase()

  return (
    <div ref={rootRef} className="relative">
      <button
        ref={triggerRef}
        type="button"
        onClick={() => setIsOpen((open) => !open)}
        aria-expanded={isOpen}
        aria-controls="user-menu-panel"
        aria-label={`Account menu for ${displayName}`}
        className="cursor-pointer flex items-center gap-2 rounded-full border border-line-strong bg-surface p-1 transition-colors hover:border-ink-faint/60 hover:bg-sand/60 sm:pr-2.5"
      >
        <span
          aria-hidden
          className="flex h-8 w-8 items-center justify-center rounded-full bg-brand-600 text-xs font-bold text-white"
        >
          {initials}
        </span>
        <span className="hidden max-w-36 truncate text-[13px] font-semibold text-ink sm:block">
          {displayName}
        </span>
        <ChevronDown
          aria-hidden
          className={cn(
            'hidden h-4 w-4 text-ink-faint transition-transform sm:block',
            isOpen && 'rotate-180',
          )}
        />
      </button>

      {isOpen && (
        <div
          id="user-menu-panel"
          className="absolute right-0 z-50 mt-2 w-[min(18rem,calc(100vw-2rem))] rounded-2xl border border-line bg-surface p-2 shadow-pop"
        >
          <div className="px-3 pt-2 pb-3">
            <p className="truncate text-sm font-semibold text-ink">
              {user.full_name || 'Operator'}
            </p>
            <p className="truncate text-[13px] text-ink-muted">{user.email}</p>
            <div className="mt-2.5 flex flex-wrap gap-1.5 text-[11px] font-semibold">
              {user.is_verified ? (
                <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2 py-0.5 text-emerald-800">
                  <CheckCircle2 className="h-3 w-3" aria-hidden />
                  Verified
                </span>
              ) : (
                <span className="inline-flex items-center gap-1 rounded-full bg-amber-50 px-2 py-0.5 text-amber-800">
                  <Clock className="h-3 w-3" aria-hidden />
                  Pending verification
                </span>
              )}
              <span className="rounded-full bg-sand px-2 py-0.5 text-ink-soft capitalize">
                {isDemo ? 'Demo, read-only' : user.role}
              </span>
              <span className="rounded-full bg-sand px-2 py-0.5 text-ink-soft capitalize">
                {user.auth_provider}
              </span>
            </div>
          </div>

          <div className="space-y-1 border-t border-line pt-2">
            {logoutError && (
              <Alert tone="error" className="mb-1 text-xs">
                {logoutError}
              </Alert>
            )}
            <Button
              variant="ghost"
              size="sm"
              fullWidth
              onClick={() => void runSignOut('one')}
              disabled={pendingAction !== null || isAuthBusy}
              loading={pendingAction === 'one'}
              loadingText="Signing out…"
              icon={<LogOut className="h-4 w-4" aria-hidden />}
              className="justify-start"
            >
              Sign out
            </Button>
            {!isDemo && (
              <Button
                variant="ghost"
                size="sm"
                fullWidth
                onClick={() => void runSignOut('all')}
                disabled={pendingAction !== null || isAuthBusy}
                loading={pendingAction === 'all'}
                loadingText="Signing out everywhere…"
                icon={<MonitorX className="h-4 w-4" aria-hidden />}
                className="justify-start"
              >
                Sign out of all devices
              </Button>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
