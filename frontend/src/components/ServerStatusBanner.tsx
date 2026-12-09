import { AlertCircle, RefreshCw } from 'lucide-react'
import { useServerStatus } from '../hooks/useServerStatus'
import { Button } from './ui/Button'
import { Spinner } from './ui/Spinner'

/** Explains Render cold starts instead of leaving the first visitor staring at errors. */
export function ServerStatusBanner() {
  const { state, retry } = useServerStatus()

  if (state === 'online' || state === 'checking') return null

  if (state === 'waking') {
    return (
      <div
        role="status"
        className="border-b border-amber-200 bg-amber-50 px-4 py-2.5 text-center text-[13px] text-amber-950"
      >
        <span className="inline-flex items-start gap-2 text-left sm:items-center">
          <Spinner className="mt-0.5 text-amber-600 sm:mt-0" />
          <span>
            <strong className="font-semibold">Waking server…</strong> The
            free-tier API sleeps when idle, so the first request can take up to
            a minute.
          </span>
        </span>
      </div>
    )
  }

  return (
    <div
      role="alert"
      className="border-b border-rose-200 bg-rose-50 px-4 py-2 text-[13px] text-rose-900"
    >
      <span className="flex flex-wrap items-center justify-center gap-x-3 gap-y-1.5">
        <span className="inline-flex items-center gap-2">
          <AlertCircle className="h-4 w-4 text-rose-600" aria-hidden />
          The server did not respond.
        </span>
        <Button
          variant="secondary"
          size="sm"
          onClick={retry}
          icon={<RefreshCw className="h-3.5 w-3.5" aria-hidden />}
          className="h-8 border-rose-300 bg-white text-rose-800 hover:border-rose-400 hover:bg-rose-100"
        >
          Retry
        </Button>
      </span>
    </div>
  )
}
