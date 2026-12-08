import { Clock, Coins, Cpu, Hash } from 'lucide-react'
import type { ChatUsage } from '../../types/chat'
import { formatCost, formatLatency } from '../../lib/format'

const PROVIDER_LABELS: Record<string, string> = {
  gemini: 'Gemini',
  groq: 'Groq',
  openai: 'OpenAI',
}

/** Provider, model, latency and estimated paid-plan cost for one answer. */
export function AnswerMeta({ usage }: { usage: ChatUsage }) {
  const provider = usage.provider
    ? (PROVIDER_LABELS[usage.provider] ?? usage.provider)
    : null
  const latency = formatLatency(usage.latency_ms)
  const cost = formatCost(usage.estimated_cost_usd)

  return (
    <dl
      aria-label="Answer details"
      className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[11px] text-slate-500"
    >
      <div className="inline-flex items-center gap-1">
        <Cpu className="h-3 w-3" aria-hidden />
        <dt className="sr-only">Provider</dt>
        <dd>
          {provider ? `${provider} · ` : ''}
          <span className="font-mono">{usage.model}</span>
        </dd>
      </div>
      {latency && (
        <div className="inline-flex items-center gap-1">
          <Clock className="h-3 w-3" aria-hidden />
          <dt className="sr-only">Latency</dt>
          <dd>{latency}</dd>
        </div>
      )}
      {cost && (
        <div
          className="inline-flex items-center gap-1"
          title="Estimated cost at paid-plan list prices, even if a free tier answered"
        >
          <Coins className="h-3 w-3" aria-hidden />
          <dt className="sr-only">Estimated cost</dt>
          <dd>{cost} est.</dd>
        </div>
      )}
      <div className="inline-flex items-center gap-1">
        <Hash className="h-3 w-3" aria-hidden />
        <dt className="sr-only">Tokens</dt>
        <dd>
          {usage.input_tokens.toLocaleString()} in ·{' '}
          {usage.output_tokens.toLocaleString()} out
        </dd>
      </div>
    </dl>
  )
}
