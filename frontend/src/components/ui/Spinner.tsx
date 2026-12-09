import { Loader2 } from 'lucide-react'
import { cn } from '../../lib/utils'

/** Decorative spinner; pair it with visible text or an aria-busy / role="status" parent. */
export function Spinner({ className }: { className?: string }) {
  return (
    <Loader2
      aria-hidden="true"
      data-testid="spinner"
      className={cn('h-4 w-4 shrink-0 animate-spin', className)}
    />
  )
}
