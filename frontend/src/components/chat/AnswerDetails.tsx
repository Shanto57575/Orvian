import { ChevronDown } from 'lucide-react'
import type { ChatUsage } from '../../types/chat'
import { formatCost, formatDay, formatLatency } from '../../lib/format'

const PROVIDER_LABELS: Record<string, string> = {
  gemini: 'Gemini',
  groq: 'Groq',
  openai: 'OpenAI',
}

interface AnswerDetailsProps {
  usage?: ChatUsage | null
  asOf?: string
  correlationId?: string
}

/**
 * Technical details for one answer (model, speed, cost, request ID), closed by default:
 * useful to check or report an answer, not needed to read it.
 */
export function AnswerDetails({
  usage,
  asOf,
  correlationId,
}: AnswerDetailsProps) {
  if (!usage && !correlationId) return null
  const provider = usage?.provider
    ? (PROVIDER_LABELS[usage.provider] ?? usage.provider)
    : null
  const latency = formatLatency(usage?.latency_ms)
  const cost = formatCost(usage?.estimated_cost_usd)

  const rows: [string, string][] = []
  if (asOf) rows.push(['Data as of', formatDay(asOf)])
  if (usage) {
    rows.push([
      'Answered by',
      provider ? `${provider} (${usage.model})` : usage.model,
    ])
    if (latency) rows.push(['Response time', latency])
    rows.push([
      'Estimated cost',
      cost ? `${cost} at paid-plan prices` : 'Not available for this model',
    ])
    rows.push([
      'Tokens',
      `${usage.input_tokens.toLocaleString()} in · ${usage.output_tokens.toLocaleString()} out`,
    ])
  }
  if (correlationId) rows.push(['Request ID', correlationId])

  return (
    <details className="group">
      <summary className="inline-flex cursor-pointer list-none items-center gap-1 rounded text-xs font-medium text-ink-muted select-none hover:text-ink [&::-webkit-details-marker]:hidden">
        Details
        <ChevronDown
          className="h-3.5 w-3.5 transition-transform group-open:rotate-180"
          aria-hidden
        />
      </summary>
      <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-xs">
        {rows.map(([label, value]) => (
          <div key={label} className="contents">
            <dt className="text-ink-muted">{label}</dt>
            <dd
              className={
                label === 'Request ID'
                  ? 'font-mono break-all text-ink-soft select-all'
                  : 'text-ink-soft'
              }
            >
              {value}
            </dd>
          </div>
        ))}
      </dl>
    </details>
  )
}
