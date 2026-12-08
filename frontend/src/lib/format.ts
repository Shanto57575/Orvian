/** Display helpers for per-answer telemetry. */

export function formatLatency(ms: number | undefined): string | null {
  if (ms === undefined || ms === null) return null
  return ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`
}

export function formatCost(usd: number | undefined): string | null {
  if (usd === undefined || usd === null) return null
  if (usd === 0) return '$0'
  if (usd < 0.0001) return '<$0.0001'
  return `$${usd.toFixed(4)}`
}
