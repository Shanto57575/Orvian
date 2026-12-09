import type { ReactNode } from 'react'
import { AlertCircle, AlertTriangle, CheckCircle2, Info } from 'lucide-react'
import { cn } from '../../lib/utils'

type Tone = 'error' | 'success' | 'info' | 'warning'

const TONES: Record<Tone, { box: string; icon: ReactNode }> = {
  error: {
    box: 'border-rose-200 bg-rose-50 text-rose-900',
    icon: <AlertCircle className="h-4 w-4 text-rose-600" aria-hidden />,
  },
  success: {
    box: 'border-emerald-200 bg-emerald-50 text-emerald-900',
    icon: <CheckCircle2 className="h-4 w-4 text-emerald-600" aria-hidden />,
  },
  info: {
    box: 'border-line bg-sand/70 text-ink-soft',
    icon: <Info className="h-4 w-4 text-brand-600" aria-hidden />,
  },
  warning: {
    box: 'border-amber-200 bg-amber-50 text-amber-950',
    icon: <AlertTriangle className="h-4 w-4 text-amber-600" aria-hidden />,
  },
}

export function Alert({
  tone,
  children,
  className,
}: {
  tone: Tone
  children: ReactNode
  className?: string
}) {
  const { box, icon } = TONES[tone]
  return (
    <div
      role={tone === 'error' ? 'alert' : 'status'}
      className={cn(
        'flex items-start gap-2.5 rounded-xl border px-3.5 py-3 text-sm leading-snug',
        box,
        className,
      )}
    >
      <span className="mt-px shrink-0">{icon}</span>
      <div className="min-w-0 break-words">{children}</div>
    </div>
  )
}
