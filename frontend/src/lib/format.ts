/** Display helpers for per-answer telemetry. */

export function formatLatency(ms: number | undefined): string | null {
  if (ms === undefined || ms === null) return null
  return ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`
}

export function formatCost(usd: number | null | undefined): string | null {
  if (usd === undefined || usd === null) return null
  if (usd === 0) return '$0'
  if (usd < 0.0001) return '<$0.0001'
  return `$${usd.toFixed(4)}`
}

const MONEY = new Intl.NumberFormat('en-US', {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
})

/** "187184.52", "USD" -> "187,184.52 USD" (amounts arrive as exact decimal strings). */
export function formatMoney(
  amount: unknown,
  currency: unknown = 'USD',
): string {
  const value = typeof amount === 'number' ? amount : Number(amount)
  const code = typeof currency === 'string' && currency ? currency : 'USD'
  return Number.isFinite(value) ? `${MONEY.format(value)} ${code}` : '—'
}

const DAY = new Intl.DateTimeFormat('en-US', {
  month: 'short',
  day: 'numeric',
  year: 'numeric',
  timeZone: 'UTC',
})
const MONTH = new Intl.DateTimeFormat('en-US', {
  month: 'short',
  year: 'numeric',
  timeZone: 'UTC',
})

/** "2026-09-01" -> "Sep 1, 2026". Business dates have no time zone, so format in UTC. */
export function formatDay(iso: unknown): string {
  if (typeof iso !== 'string') return '—'
  const date = new Date(`${iso.slice(0, 10)}T00:00:00Z`)
  return Number.isNaN(date.getTime()) ? iso : DAY.format(date)
}

/** An API timestamp in the reader's own time zone: "Dec 25, 2026, 2:05 PM". */
export function formatDateTime(iso: string): string {
  const date = new Date(iso)
  return Number.isNaN(date.getTime())
    ? iso
    : date.toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' })
}

/** "2026-11" -> "Nov 2026". */
export function formatMonth(iso: unknown): string {
  if (typeof iso !== 'string') return '—'
  const date = new Date(`${iso.slice(0, 7)}-01T00:00:00Z`)
  return Number.isNaN(date.getTime()) ? iso : MONTH.format(date)
}

export function plural(count: number, one: string, many = `${one}s`): string {
  return `${count.toLocaleString('en-US')} ${count === 1 ? one : many}`
}
