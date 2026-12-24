import { AlertTriangle, ChevronDown, Database } from 'lucide-react'
import type { ReactNode } from 'react'
import {
  citationKey,
  type DataSource,
  type SourceTable,
} from '../../lib/sources'
import { formatDay } from '../../lib/format'
import { cn } from '../../lib/utils'
import { AnswerMarkdown } from './LazyAnswerMarkdown'
import type { DocumentCitation } from '../../types/chat'

interface AnswerSourcesProps {
  /** Prefix for element ids, unique per answer. */
  idPrefix: string
  data: DataSource[]
  citations: DocumentCitation[]
  openKey: string | null
  onToggle: (key: string) => void
}

/** "Based on": the records and policy sections behind an answer, each expandable. */
export function AnswerSources({
  idPrefix,
  data,
  citations,
  openKey,
  onToggle,
}: AnswerSourcesProps) {
  if (data.length === 0 && citations.length === 0) return null
  return (
    <section aria-label="Sources for this answer" className="space-y-2">
      <h3 className="text-xs font-semibold text-ink-muted">Based on</h3>
      <ul className="space-y-1.5">
        {data.map((source) => (
          <SourceRow
            key={source.key}
            id={`${idPrefix}-${source.key}`}
            open={openKey === source.key}
            onToggle={() => onToggle(source.key)}
            icon={
              source.failed ? (
                <AlertTriangle className="h-3.5 w-3.5" aria-hidden />
              ) : (
                <Database className="h-3.5 w-3.5" aria-hidden />
              )
            }
            tone={source.failed ? 'warning' : 'data'}
            title={source.title}
            scope={source.scope}
            summary={source.summary}
            expandable={hasDetail(source)}
          >
            <DataDetail source={source} />
          </SourceRow>
        ))}
        {citations.map((cite, index) => {
          const key = citationKey(cite.citation_id)
          return (
            <SourceRow
              key={key}
              id={`${idPrefix}-${key}`}
              open={openKey === key}
              onToggle={() => onToggle(key)}
              icon={
                <span className="text-[11px] font-bold tabular-nums">
                  {index + 1}
                </span>
              }
              tone="policy"
              title={cite.section_title}
              scope={`${cite.document_title} · ${cite.version.startsWith('v') ? cite.version : `v${cite.version}`}`}
              expandable
            >
              <blockquote className="border-l-2 border-brand-400 pl-3">
                <AnswerMarkdown
                  text={excerptBody(cite.excerpt)}
                  className="text-[13px] text-ink-soft"
                />
              </blockquote>
              <p className="mt-2 text-xs text-ink-muted">
                Effective {formatDay(cite.effective_date)} · page{' '}
                {cite.page_number}
              </p>
            </SourceRow>
          )
        })}
      </ul>
    </section>
  )
}

/** Excerpts start with a "[Document — Section]" line that repeats the row's title. */
function excerptBody(excerpt: string): string {
  return excerpt.replace(/^\s*\[[^\]\n]*\]\s*\n/, '')
}

function hasDetail(source: DataSource): boolean {
  return Boolean(
    source.note || source.facts?.length || source.table || source.footnote,
  )
}

const TONES = {
  data: 'bg-sand text-ink-soft',
  policy: 'bg-brand-100 text-brand-800',
  warning: 'bg-amber-100 text-amber-800',
} as const

function SourceRow({
  id,
  open,
  onToggle,
  icon,
  tone,
  title,
  scope,
  summary,
  expandable,
  children,
}: {
  id: string
  open: boolean
  onToggle: () => void
  icon: ReactNode
  tone: keyof typeof TONES
  title: string
  scope?: string
  summary?: string
  expandable: boolean
  children: ReactNode
}) {
  const heading = (
    <>
      <span
        className={cn(
          'mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-md',
          TONES[tone],
        )}
      >
        {icon}
      </span>
      <span className="min-w-0 flex-1">
        <span className="block text-[13px] font-semibold text-ink">
          {title}
          {scope && (
            <span className="font-normal text-ink-muted"> · {scope}</span>
          )}
        </span>
        {summary && (
          <span className="mt-0.5 block text-[13px] text-ink-soft">
            {summary}
          </span>
        )}
      </span>
    </>
  )
  return (
    <li
      id={id}
      className={cn(
        'scroll-mt-24 rounded-xl border bg-canvas transition-colors',
        open ? 'border-brand-200' : 'border-line',
      )}
    >
      {expandable ? (
        <button
          type="button"
          onClick={onToggle}
          aria-expanded={open}
          aria-controls={`${id}-detail`}
          className="flex w-full cursor-pointer items-start gap-2.5 rounded-xl px-3 py-2.5 text-left hover:bg-brand-50/60"
        >
          {heading}
          <ChevronDown
            className={cn(
              'mt-1 h-4 w-4 shrink-0 text-ink-faint transition-transform',
              open && 'rotate-180',
            )}
            aria-hidden
          />
        </button>
      ) : (
        <div className="flex items-start gap-2.5 px-3 py-2.5">{heading}</div>
      )}
      {expandable && open && (
        <div id={`${id}-detail`} className="border-t border-line px-3 py-3">
          {children}
        </div>
      )}
    </li>
  )
}

function DataDetail({ source }: { source: DataSource }) {
  return (
    <div className="space-y-3">
      {source.note && (
        <p className="text-xs leading-relaxed text-ink-muted">
          <span className="font-semibold text-ink-soft">
            How it's counted:{' '}
          </span>
          {source.note}
        </p>
      )}
      {source.facts && source.facts.length > 0 && (
        <dl className="grid grid-cols-1 gap-x-6 gap-y-1.5 text-[13px] sm:grid-cols-2">
          {source.facts.map(([label, value]) => (
            <div key={label} className="flex justify-between gap-3">
              <dt className="text-ink-muted">{label}</dt>
              <dd className="text-right font-medium text-ink tabular-nums">
                {value}
              </dd>
            </div>
          ))}
        </dl>
      )}
      {source.table && <SourceTableView table={source.table} />}
      {source.footnote && (
        <p className="text-xs text-ink-muted">{source.footnote}</p>
      )}
    </div>
  )
}

function SourceTableView({ table }: { table: SourceTable }) {
  const numeric = new Set(table.numeric ?? [])
  return (
    <div className="max-h-80 overflow-auto rounded-lg border border-line">
      <table className="w-full border-collapse text-[13px]">
        <thead className="sticky top-0 bg-sand">
          <tr>
            {table.columns.map((col, i) => (
              <th
                key={col}
                scope="col"
                className={cn(
                  'border-b border-line px-3 py-2 font-semibold whitespace-nowrap text-ink-soft',
                  numeric.has(i) ? 'text-right' : 'text-left',
                )}
              >
                {col}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {table.rows.map((row, r) => (
            <tr key={r} className="odd:bg-surface even:bg-canvas">
              {row.map((cell, i) => (
                <td
                  key={i}
                  className={cn(
                    'border-b border-line/60 px-3 py-1.5 align-top',
                    numeric.has(i)
                      ? 'text-right tabular-nums whitespace-nowrap'
                      : '',
                  )}
                >
                  {cell}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
