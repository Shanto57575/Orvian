import { useState } from 'react'
import { PlayCircle } from 'lucide-react'
import { ApiError } from '../../api/auth'
import { useAuth } from '../../context/useAuth'
import { useServerStatus } from '../../hooks/useServerStatus'
import { cn } from '../../lib/utils'
import { Button } from '../ui/Button'

interface TryDemoButtonProps {
  size?: 'sm' | 'lg'
  onSignedIn?: () => void
  className?: string
}

/** One click: signs in to the shared, read-only demo account with seeded synthetic data. */
export function TryDemoButton({
  size = 'sm',
  onSignedIn,
  className,
}: TryDemoButtonProps) {
  const { demoLogin, isAuthBusy } = useAuth()
  const { state } = useServerStatus()
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const waking = state === 'checking' || state === 'waking'

  const handleClick = async () => {
    if (pending || isAuthBusy) return
    setError(null)
    setPending(true)
    try {
      await demoLogin()
      onSignedIn?.()
    } catch (err: unknown) {
      setError(
        err instanceof ApiError && err.status === 404
          ? 'The demo is not enabled on this server.'
          : err instanceof Error
            ? err.message
            : 'The demo is not available right now.',
      )
    } finally {
      setPending(false)
    }
  }

  return (
    <div className={cn('flex flex-col items-start gap-1', className)}>
      <Button
        size={size === 'lg' ? 'lg' : 'sm'}
        onClick={handleClick}
        disabled={isAuthBusy || state === 'offline'}
        loading={pending || waking}
        loadingText={waking ? 'Waking server…' : 'Opening demo…'}
        icon={<PlayCircle className="h-4 w-4" aria-hidden />}
      >
        Try the demo
      </Button>
      {error && (
        <p role="alert" className="max-w-56 text-xs text-rose-700">
          {error}
        </p>
      )}
    </div>
  )
}
