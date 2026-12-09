/**
 * Turns the assistant's tool calls into plain-language sources a business reader can check:
 * what was read, for which period, what it found, and the records behind it.
 */
import type { ToolCallTrace } from '../types/chat'
import { formatDay, formatMoney, formatMonth, plural } from './format'

/** Key of a policy citation's row in the sources list. */
export const citationKey = (id: string) => `cite:${id}`

export interface SourceTable {
  columns: string[]
  rows: string[][]
  /** Columns holding numbers, aligned right. */
  numeric?: number[]
}

export interface DataSource {
  key: string
  title: string
  scope?: string
  summary?: string
  /** How the figures were counted, in the server's own words. */
  note?: string
  facts?: [string, string][]
  table?: SourceTable
  footnote?: string
  failed?: boolean
}

/** What the assistant is doing while a lookup runs. */
export const STEP_LABELS: Record<string, string> = {
  get_revenue_summary: 'Reading invoices and payments',
  list_unpaid_invoices: 'Checking unpaid invoices',
  get_customer_summary: 'Reading the customer account',
  search_customers: 'Finding the customer',
  get_monthly_trend: 'Reading monthly totals',
  search_policy_documents: 'Searching company policies',
}

const TITLES = {
  get_revenue_summary: 'Invoices and payments',
  list_unpaid_invoices: 'Unpaid invoices',
  get_customer_summary: 'Customer account',
  search_customers: 'Customer search',
  get_monthly_trend: 'Monthly totals',
  search_policy_documents: 'Company policies',
} as const

type Row = Record<string, unknown>

const rows = (value: unknown): Row[] =>
  Array.isArray(value)
    ? value.filter((v): v is Row => typeof v === 'object' && v !== null)
    : []
const text = (value: unknown): string =>
  typeof value === 'string' ? value : value == null ? '' : String(value)
const count = (value: unknown): number => {
  const n = Number(value)
  return Number.isFinite(n) ? n : 0
}

function revenueSummary(result: Row, args: Row): Omit<DataSource, 'key'> {
  const totals = rows(result.totals)
  const first = totals[0]
  return {
    title: TITLES.get_revenue_summary,
    scope: `${formatDay(result.period_start ?? args.start_date)} – ${formatDay(
      result.period_end ?? args.end_date,
    )}`,
    summary: first
      ? `Invoiced ${formatMoney(first.invoiced, first.currency)} (${plural(
          count(first.invoice_count),
          'invoice',
        )}) · Collected ${formatMoney(first.collected, first.currency)} (${plural(
          count(first.payment_count),
          'payment',
        )})`
      : 'No invoices or payments in this period',
    note: text(result.definitions) || undefined,
    table:
      totals.length > 1
        ? {
            columns: ['Currency', 'Invoiced', 'Collected'],
            rows: totals.map((t) => [
              text(t.currency),
              formatMoney(t.invoiced, t.currency),
              formatMoney(t.collected, t.currency),
            ]),
            numeric: [1, 2],
          }
        : undefined,
  }
}

function unpaidInvoices(result: Row): Omit<DataSource, 'key'> {
  const overdue = Boolean(result.overdue_only)
  const minDays = count(result.min_days_overdue)
  const qualifiers = [
    result.disputed_only ? 'disputed' : '',
    minDays > 1 ? `at least ${plural(minDays, 'day')} overdue` : '',
    result.customer_ref ? `for ${text(result.customer_ref)}` : '',
  ].filter(Boolean)
  const totals = rows(result.totals)
  const invoices = rows(result.invoices)
  const matching = count(result.total_matching)
  const outstanding = totals
    .map((t) => formatMoney(t.outstanding, t.currency))
    .join(' + ')
  return {
    title: overdue ? 'Overdue invoices' : TITLES.list_unpaid_invoices,
    scope: [`As of ${formatDay(result.as_of)}`, ...qualifiers].join(' · '),
    summary:
      matching === 0
        ? 'None found'
        : [
            plural(matching, 'invoice'),
            outstanding && `${outstanding} outstanding`,
          ]
            .filter(Boolean)
            .join(' · '),
    facts: rows(result.aging).map((bucket) => [
      `${text(bucket.bucket)} days overdue`,
      `${formatMoney(bucket.outstanding, bucket.currency)} (${plural(
        count(bucket.invoice_count),
        'invoice',
      )})`,
    ]),
    table: invoices.length
      ? {
          columns: ['Invoice', 'Customer', 'Due', 'Days late', 'Outstanding'],
          rows: invoices.map((inv) => [
            text(inv.invoice_number) + (inv.disputed ? ' (disputed)' : ''),
            text(inv.customer_name),
            formatDay(inv.due_date),
            count(inv.days_overdue) > 0
              ? count(inv.days_overdue).toLocaleString('en-US')
              : '—',
            formatMoney(inv.outstanding, inv.currency),
          ]),
          numeric: [3, 4],
        }
      : undefined,
    footnote:
      result.truncated && invoices.length < matching
        ? `Showing ${invoices.length} of ${matching}, most overdue first.`
        : undefined,
  }
}

function customerSummary(result: Row): Omit<DataSource, 'key'> {
  if (!result.found) {
    return { title: TITLES.get_customer_summary, summary: 'Customer not found' }
  }
  const t = rows(result.totals)[0] ?? {}
  const cur = t.currency
  return {
    title: TITLES.get_customer_summary,
    scope: `${text(result.name)} · as of ${formatDay(result.as_of)}`,
    summary: `${formatMoney(t.outstanding, cur)} outstanding · ${plural(
      count(t.open_invoice_count),
      'open invoice',
    )}`,
    facts: [
      ['Customer ID', text(result.customer_ref)],
      ['Segment', text(result.segment).replace('_', '-')],
      ['Industry', text(result.industry)],
      ['Country', text(result.country)],
      ['Invoiced to date', formatMoney(t.invoiced, cur)],
      ['Collected to date', formatMoney(t.collected, cur)],
      ['Overdue', formatMoney(t.overdue_outstanding, cur)],
      ['Last payment', formatDay(result.last_payment_date)],
    ].filter(([, value]) => value && value !== '—') as [string, string][],
  }
}

function customerSearch(result: Row): Omit<DataSource, 'key'> {
  const matches = rows(result.matches)
  return {
    title: TITLES.search_customers,
    scope: `“${text(result.query)}”`,
    summary: matches.length
      ? plural(matches.length, 'match', 'matches')
      : 'No matches',
    table: matches.length
      ? {
          columns: ['Customer', 'ID', 'Segment', 'Country'],
          rows: matches.map((m) => [
            text(m.name),
            text(m.customer_ref),
            text(m.segment).replace('_', '-'),
            text(m.country),
          ]),
        }
      : undefined,
  }
}

function monthlyTrend(result: Row): Omit<DataSource, 'key'> {
  const points = rows(result.points)
  return {
    title: TITLES.get_monthly_trend,
    scope: `${formatMonth(result.start_month)} – ${formatMonth(result.end_month)}`,
    summary: points.length
      ? plural(points.length, 'month')
      : 'No data in this range',
    note: text(result.definitions) || undefined,
    table: points.length
      ? {
          columns: ['Month', 'Invoiced', 'Collected'],
          rows: points.map((p) => [
            formatMonth(p.month),
            formatMoney(p.invoiced, p.currency),
            formatMoney(p.collected, p.currency),
          ]),
          numeric: [1, 2],
        }
      : undefined,
  }
}

/**
 * The source behind one tool call, or null when it is better shown elsewhere (policy
 * excerpts appear as citations).
 */
export function describeToolCall(
  trace: ToolCallTrace,
  index: number,
): DataSource | null {
  const key = `${trace.name}-${index}`
  const title: string =
    TITLES[trace.name as keyof typeof TITLES] ?? 'Data lookup'
  if (!trace.ok) {
    return {
      key,
      title,
      summary: "This lookup didn't complete, so the answer doesn't use it.",
      failed: true,
    }
  }
  const result = (trace.result ?? {}) as Row
  const args = (trace.arguments ?? {}) as Row
  switch (trace.name) {
    case 'get_revenue_summary':
      return { key, ...revenueSummary(result, args) }
    case 'list_unpaid_invoices':
      return { key, ...unpaidInvoices(result) }
    case 'get_customer_summary':
      return { key, ...customerSummary(result) }
    case 'search_customers':
      return { key, ...customerSearch(result) }
    case 'get_monthly_trend':
      return { key, ...monthlyTrend(result) }
    case 'search_policy_documents':
      return result.has_evidence
        ? null
        : { key, title, summary: 'No policy section covers this question.' }
    default:
      return { key, title }
  }
}
