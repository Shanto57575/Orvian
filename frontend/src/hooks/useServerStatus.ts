import { useQuery } from '@tanstack/react-query'

/** Per-attempt timeout: a sleeping Render instance can hold a request open for a long time. */
export const HEALTH_ATTEMPT_TIMEOUT_MS = 8_000
/** Delay between attempts while the server wakes up. */
export const HEALTH_RETRY_DELAY_MS = 4_000
/** Attempts before giving up (~2 minutes in total) and offering a manual retry. */
export const HEALTH_MAX_RETRIES = 12

export type ServerState = 'checking' | 'waking' | 'online' | 'offline'

export interface HealthResponse {
  status: string
  project: string
  environment: string
}

export async function fetchHealth(
  signal?: AbortSignal,
): Promise<HealthResponse> {
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), HEALTH_ATTEMPT_TIMEOUT_MS)
  const onAbort = () => controller.abort()
  signal?.addEventListener('abort', onAbort)
  try {
    const response = await fetch('/api/v1/health', {
      signal: controller.signal,
      headers: { Accept: 'application/json' },
    })
    if (!response.ok) {
      throw new Error(`Health check failed with status ${response.status}`)
    }
    return (await response.json()) as HealthResponse
  } finally {
    clearTimeout(timer)
    signal?.removeEventListener('abort', onAbort)
  }
}

/**
 * Tracks whether the API is reachable. Free hosting (Render) sleeps when idle, so the first
 * request after a quiet period can take 30-60 s: while health checks keep failing we report
 * 'waking' and retry, then 'offline' with a manual retry.
 */
export function useServerStatus(): {
  state: ServerState
  attempts: number
  retry: () => void
} {
  const query = useQuery({
    queryKey: ['health'],
    queryFn: ({ signal }) => fetchHealth(signal),
    retry: HEALTH_MAX_RETRIES,
    retryDelay: HEALTH_RETRY_DELAY_MS,
    staleTime: 5 * 60 * 1000,
    refetchOnWindowFocus: false,
  })

  let state: ServerState
  if (query.isSuccess) state = 'online'
  else if (query.isError) state = 'offline'
  else if (query.failureCount > 0) state = 'waking'
  else state = 'checking'

  return {
    state,
    attempts: query.failureCount,
    retry: () => {
      void query.refetch()
    },
  }
}
