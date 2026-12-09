import { useState } from 'react'
import { Loader2, PlayCircle } from 'lucide-react'
import { useAuth } from '../../context/useAuth'
import { useServerStatus } from '../../hooks/useServerStatus'

interface TryDemoButtonProps {
  size?: 'sm' | 'lg'
  onSignedIn?: () => void
}

/** One click: signs in to the shared, read-only demo account with seeded synthetic data. */
export function TryDemoButton({ size = 'sm', onSignedIn }: TryDemoButtonProps) {
  const { demoLogin } = useAuth()
  const { state } = useServerStatus()
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const waking = state === 'checking' || state === 'waking'
  const disabled = pending || waking || state === 'offline'

  const handleClick = async () => {
    setError(null)
    setPending(true)
    try {
      await demoLogin()
      onSignedIn?.()
    } catch (err: unknown) {
      setError(
        err instanceof Error
          ? err.message
          : 'The demo is not available right now.',
      )
    } finally {
      setPending(false)
    }
  }

  const sizeClasses =
    size === 'lg' ? 'px-5 py-2.5 text-sm' : 'px-3.5 py-2 text-xs'

  return (
    <div className="flex flex-col items-start gap-1">
      <button
        type="button"
        onClick={handleClick}
        disabled={disabled}
        className={`cursor-pointer inline-flex items-center gap-2 rounded-lg bg-slate-900 font-semibold text-white shadow-xs transition hover:bg-slate-700 disabled:cursor-not-allowed disabled:opacity-60 ${sizeClasses}`}
      >
        {pending || waking ? (
          <Loader2 className="h-4 w-4 animate-spin" />
        ) : (
          <PlayCircle className="h-4 w-4" />
        )}
        <span>{waking ? 'Waking server…' : 'Try the demo'}</span>
      </button>
      {error && (
        <p role="alert" className="text-[11px] text-rose-700">
          {error}
        </p>
      )}
    </div>
  )
}
