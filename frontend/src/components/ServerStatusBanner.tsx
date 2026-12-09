import { AlertCircle, Loader2, RefreshCw } from 'lucide-react'
import { useServerStatus } from '../hooks/useServerStatus'

/** Explains Render cold starts instead of leaving the first visitor staring at errors. */
export function ServerStatusBanner() {
  const { state, retry } = useServerStatus()

  if (state === 'online' || state === 'checking') return null

  if (state === 'waking') {
    return (
      <div
        role="status"
        className="border-b border-amber-200 bg-amber-50 px-6 py-2.5 text-center text-xs text-amber-900"
      >
        <span className="inline-flex items-center gap-2">
          <Loader2 className="h-3.5 w-3.5 animate-spin" />
          <span>
            <strong>Waking server…</strong> The free-tier API sleeps when idle;
            the first request can take up to a minute.
          </span>
        </span>
      </div>
    )
  }

  return (
    <div
      role="alert"
      className="border-b border-rose-200 bg-rose-50 px-6 py-2.5 text-center text-xs text-rose-900"
    >
      <span className="inline-flex flex-wrap items-center justify-center gap-2">
        <AlertCircle className="h-3.5 w-3.5" />
        <span>The server did not respond.</span>
        <button
          type="button"
          onClick={retry}
          className="cursor-pointer inline-flex items-center gap-1 rounded-md border border-rose-300 bg-white px-2 py-0.5 font-semibold text-rose-800 hover:bg-rose-100"
        >
          <RefreshCw className="h-3 w-3" />
          Retry
        </button>
      </span>
    </div>
  )
}
