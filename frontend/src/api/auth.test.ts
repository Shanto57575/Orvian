import { afterEach, describe, expect, it, vi } from 'vitest'
import { apiRequest } from './auth'

type FetchMock = ReturnType<typeof mockFetch>

function mockFetch() {
  const fetchMock = vi.fn(
    async (_input: RequestInfo | URL, _init?: RequestInit) =>
      new Response('{}', { status: 200 }),
  )
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

function lastInit(fetchMock: FetchMock): RequestInit {
  return fetchMock.mock.calls.at(-1)?.[1] ?? {}
}

function lastHeaders(fetchMock: FetchMock): Headers {
  return new Headers(lastInit(fetchMock).headers)
}

describe('apiRequest security headers', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
    document.cookie =
      'orvian_csrf=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/'
  })

  it('marks every request as a script request and sends cookies', async () => {
    const fetchMock = mockFetch()

    await apiRequest('/api/v1/auth/demo-login', { method: 'POST' })

    expect(lastHeaders(fetchMock).get('X-Requested-With')).toBe(
      'XMLHttpRequest',
    )
    expect(lastInit(fetchMock).credentials).toBe('include')
  })

  it('echoes the CSRF cookie on state-changing requests only', async () => {
    document.cookie = 'orvian_csrf=tok%2Den; path=/'
    const fetchMock = mockFetch()

    await apiRequest('/api/v1/auth/logout', { method: 'POST' })
    expect(lastHeaders(fetchMock).get('X-CSRF-Token')).toBe('tok-en')

    await apiRequest('/api/v1/auth/me')
    expect(lastHeaders(fetchMock).has('X-CSRF-Token')).toBe(false)
  })

  it('repairs a stale CSRF cookie via /auth/me and retries once', async () => {
    document.cookie = 'orvian_csrf=stale; path=/'
    const fetchMock = vi.fn(
      async (input: RequestInfo | URL, _init?: RequestInit) => {
        const url = String(input)
        if (url.endsWith('/auth/me')) {
          document.cookie = 'orvian_csrf=fresh; path=/'
          return new Response('{}', { status: 200 })
        }
        const sent = new Headers(_init?.headers).get('X-CSRF-Token')
        if (sent === 'fresh') {
          return new Response('{"ok": true}', {
            status: 200,
            headers: { 'Content-Type': 'application/json' },
          })
        }
        return new Response(
          JSON.stringify({
            detail: 'CSRF validation failed. Missing or invalid X-CSRF-Token.',
          }),
          { status: 403, headers: { 'Content-Type': 'application/json' } },
        )
      },
    )
    vi.stubGlobal('fetch', fetchMock)

    await expect(
      apiRequest('/api/v1/chat', { method: 'POST', body: '{}' }),
    ).resolves.toEqual({ ok: true })
    expect(fetchMock).toHaveBeenCalledTimes(3)
  })

  it('accepts an empty reply that is labelled as JSON', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(
        async () =>
          new Response(null, {
            status: 204,
            headers: { 'Content-Type': 'application/json' },
          }),
      ),
    )
    await expect(
      apiRequest('/api/v1/documents/DOC-1', { method: 'DELETE' }),
    ).resolves.toBeUndefined()
  })

  it('does not loop when the CSRF retry also fails', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) =>
      String(input).endsWith('/auth/me')
        ? new Response('{}', { status: 200 })
        : new Response(JSON.stringify({ detail: 'CSRF validation failed.' }), {
            status: 403,
            headers: { 'Content-Type': 'application/json' },
          }),
    )
    vi.stubGlobal('fetch', fetchMock)
    await expect(
      apiRequest('/api/v1/auth/logout', { method: 'POST' }),
    ).rejects.toMatchObject({ status: 403 })
    expect(fetchMock).toHaveBeenCalledTimes(3)
  })
})
