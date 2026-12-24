import { useMemo, useState } from 'react'
import { AlertCircle, CircleStop, Database, ShieldAlert } from 'lucide-react'
import { cn } from '../../lib/utils'
import {
  STEP_LABELS,
  citationKey,
  describeToolCall,
  type DataSource,
} from '../../lib/sources'
import type { ChatMessageItem } from '../../types/chat'
import { Spinner } from '../ui/Spinner'
import { AnswerDetails } from './AnswerDetails'
import { AnswerMarkdown } from './LazyAnswerMarkdown'
import { AnswerSources } from './AnswerSources'

const BADGE =
  'inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] font-semibold'

/** Shown only when an answer is not a normal, checked answer. */
function StatusBadge({ status }: { status?: ChatMessageItem['status'] }) {
  switch (status) {
    case 'no_data':
      return (
        <span className={cn(BADGE, 'border-line-strong bg-sand text-ink-soft')}>
          <Database className="h-3 w-3" aria-hidden />
          No data
        </span>
      )
    case 'limit_reached':
      return (
        <span
          className={cn(BADGE, 'border-amber-200 bg-amber-50 text-amber-800')}
        >
          <AlertCircle className="h-3 w-3" aria-hidden />
          Stopped at lookup limit
        </span>
      )
    case 'ungrounded':
      return (
        <span
          className={cn(
            BADGE,
            'border-violet-200 bg-violet-50 text-violet-800',
          )}
        >
          <ShieldAlert className="h-3 w-3" aria-hidden />
          Couldn't verify
        </span>
      )
    case 'error':
      return (
        <span className={cn(BADGE, 'border-rose-200 bg-rose-50 text-rose-800')}>
          <AlertCircle className="h-3 w-3" aria-hidden />
          Error
        </span>
      )
    case 'stopped':
      return (
        <span
          className={cn(BADGE, 'border-line-strong bg-sand text-ink-muted')}
        >
          <CircleStop className="h-3 w-3" aria-hidden />
          Stopped
        </span>
      )
    default:
      return null
  }
}

/** One finished answer: the text, what it's based on, and closed-by-default details. */
export function AssistantMessage({ message }: { message: ChatMessageItem }) {
  const [openKey, setOpenKey] = useState<string | null>(null)
  const failed = message.status === 'error' || message.status === 'stopped'
  const citations = useMemo(() => message.citations ?? [], [message.citations])
  const dataSources = useMemo(
    () =>
      (message.tool_calls ?? [])
        .map((trace, index) => describeToolCall(trace, index))
        .filter((source): source is DataSource => source !== null),
    [message.tool_calls],
  )
  const idPrefix = `answer-${message.id}`

  const showCitation = (citationId: string) => {
    const key = citationKey(citationId)
    setOpenKey(key)
    requestAnimationFrame(() =>
      document
        .getElementById(`${idPrefix}-${key}`)
        ?.scrollIntoView?.({ block: 'nearest', behavior: 'smooth' }),
    )
  }

  return (
    <article
      aria-label="Answer"
      className={cn(
        'space-y-4 rounded-2xl border p-4 sm:p-5',
        message.status === 'error'
          ? 'border-rose-200 bg-rose-50/60'
          : message.status === 'stopped'
            ? 'border-dashed border-line-strong bg-canvas'
            : 'border-line bg-surface',
      )}
    >
      {message.status && message.status !== 'ok' && (
        <StatusBadge status={message.status} />
      )}

      {failed ? (
        <p
          className={cn(
            'text-[15px] leading-relaxed',
            message.status === 'error' ? 'text-rose-900' : 'text-ink-muted',
          )}
        >
          {message.content}
        </p>
      ) : (
        <AnswerMarkdown
          text={message.content}
          citationIds={citations.map((c) => c.citation_id)}
          onCitation={showCitation}
        />
      )}

      {message.status === 'error' && message.correlation_id && (
        <p className="font-mono text-[11px] text-rose-700">
          Request ID: {message.correlation_id}
        </p>
      )}

      {!failed && (
        <AnswerSources
          idPrefix={idPrefix}
          data={dataSources}
          citations={citations}
          openKey={openKey}
          onToggle={(key) =>
            setOpenKey((current) => (current === key ? null : key))
          }
        />
      )}

      <footer className="flex items-start justify-between gap-3 border-t border-line pt-3">
        {failed ? (
          <span />
        ) : (
          <AnswerDetails
            usage={message.usage}
            asOf={message.as_of}
            correlationId={message.correlation_id}
          />
        )}
        <span className="shrink-0 text-[11px] text-ink-faint tabular-nums">
          {message.timestamp}
        </span>
      </footer>
    </article>
  )
}

export interface LiveAnswerState {
  steps: string[]
  text: string
}

/** The answer while it is being produced: what is being looked up, then the text so far. */
export function LiveAnswer({ live }: { live: LiveAnswerState }) {
  const lastStep = live.steps[live.steps.length - 1]
  const label = lastStep
    ? (STEP_LABELS[lastStep] ?? 'Looking up your data')
    : 'Working out what to look up'
  return (
    <article
      aria-label="Answer in progress"
      className="space-y-3 rounded-2xl border border-line bg-surface p-4 sm:p-5"
    >
      {live.text && <AnswerMarkdown text={live.text} />}
      <p
        role="status"
        className="flex items-center gap-2 text-[13px] text-ink-muted"
      >
        <Spinner className="text-brand-600" />
        <span>{live.text ? 'Writing the answer…' : `${label}…`}</span>
      </p>
    </article>
  )
}
